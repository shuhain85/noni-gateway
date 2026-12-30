import json
import unittest
from apply import validate, cfg_for_lan, settings, Invalid

class RouterTests(unittest.TestCase):
    def setUp(self):
        self.allowed={'10.0.0.42'}
        self.local={'10.0.0.1'}
        self.route=dict(host='site.example.test',address='10.0.0.42',http_port=80,https_port=443,enabled=True)
    def check(self, routes):
        return validate(json.dumps(dict(version=1,routes=routes)).encode(),self.allowed,self.local)
    def test_valid(self):
        self.assertEqual(self.check([self.route])['routes'],[self.route])
    def test_invalid_targets_and_fields(self):
        for change in (dict(address='10.0.0.99'),dict(address='8.8.8.8'),dict(address='10.0.0.1'),dict(host='a.test\n bind *:80'),dict(http_port=True),dict(enabled=1),dict(https_port=0),dict(extra=1)):
            with self.subTest(change=change),self.assertRaises(Invalid):
                self.check([{**self.route,**change}])
    def test_duplicate(self):
        with self.assertRaises(Invalid): self.check([self.route,self.route])
        with self.assertRaises(Invalid): validate(b'{"version":1,"version":1,"routes":[]}',self.allowed,self.local)
    def test_lan_binds_only(self):
        rendered='# NONI Gateway preview ONLY\nfrontend http\n    bind 127.0.0.1:18080\nfrontend tls\n    bind 127.0.0.1:18443\n'
        config=cfg_for_lan(rendered,'10.0.0.1','10.0.0.0/24').decode()
        self.assertIn('bind 10.0.0.1:18080',config)
        self.assertIn('bind 10.0.0.1:18443',config)
        self.assertEqual(config.count('tcp-request connection reject unless { src 10.0.0.0/24 }'),2)
        with self.assertRaises(Invalid): cfg_for_lan(rendered+'    bind *:443\n','10.0.0.1','10.0.0.0/24')
    def test_settings(self):
        self.assertEqual(settings(dict(bind_ip='10.0.0.1',trusted_cidr='10.0.0.0/24',allowed_backends=['10.0.0.42']))[2],self.allowed)
        with self.assertRaises(Invalid): settings(dict(bind_ip='10.0.0.1',trusted_cidr='10.0.0.0/24',allowed_backends=['10.0.0.1']))
