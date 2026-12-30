import json
import ipaddress
import unittest
from apply import validate, cfg_for_lan, settings, Invalid

class RouterTests(unittest.TestCase):
    def setUp(self):
        self.net=ipaddress.IPv4Network('10.0.0.0/24')
        self.local={'10.0.0.1'}
        self.route=dict(host='site.example.test',address='10.0.0.42',http_port=80,https_port=443,enabled=True)
    def check(self, routes):
        return validate(json.dumps(dict(version=1,routes=routes)).encode(),self.local,self.net)
    def test_valid(self):
        self.assertEqual(self.check([self.route])['routes'],[self.route])
    def test_new_private_destinations_need_no_installer_changes(self):
        for address in ('10.0.0.99','172.16.5.10','192.168.50.25'):
            route={**self.route,'address':address}
            self.assertEqual(self.check([route])['routes'],[route])
    def test_invalid_targets_and_fields(self):
        for change in (dict(address='10.0.0.0'),dict(address='10.0.0.255'),dict(address='127.0.0.1'),dict(address='169.254.169.254'),dict(address='8.8.8.8'),dict(address='10.0.0.1'),dict(host='a.test\n bind *:80'),dict(http_port=True),dict(enabled=1),dict(https_port=0),dict(extra=1)):
            with self.subTest(change=change),self.assertRaises(Invalid):
                self.check([{**self.route,**change}])
    def test_duplicate(self):
        with self.assertRaises(Invalid): self.check([self.route,self.route])
        with self.assertRaises(Invalid): validate(b'{"version":1,"version":1,"routes":[]}',self.local,self.net)
    def test_lan_binds_only(self):
        rendered='# NONI Gateway preview ONLY\nfrontend http\n    bind 127.0.0.1:18080\nfrontend tls\n    bind 127.0.0.1:18443\n'
        config=cfg_for_lan(rendered,'10.0.0.1','10.0.0.0/24').decode()
        self.assertIn('bind 10.0.0.1:18080',config)
        self.assertIn('bind 10.0.0.1:18443',config)
        self.assertEqual(config.count('tcp-request connection reject unless { src 10.0.0.0/24 }'),2)
        with self.assertRaises(Invalid): cfg_for_lan(rendered+'    bind *:443\n','10.0.0.1','10.0.0.0/24')
    def test_settings(self):
        self.assertEqual(settings(dict(bind_ip='10.0.0.1',trusted_cidr='10.0.0.0/24')),('10.0.0.1','10.0.0.0/24'))
        with self.assertRaises(Invalid): settings(dict(bind_ip='10.0.0.1',trusted_cidr='10.0.1.0/24'))
        with self.assertRaises(Invalid): settings(dict(bind_ip='10.0.0.1',trusted_cidr='10.0.0.0/24',allowed_backends=[]))
