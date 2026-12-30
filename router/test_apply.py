import json
import ipaddress
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
import apply as worker
from apply import validate, cfg_for_lan, settings, Invalid, detect_settings, validate_binding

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

    def test_detect_existing_management_interface(self):
        assigned={'10.0.0.1':self.net,'192.168.50.2':ipaddress.IPv4Network('192.168.50.0/24')}
        self.assertEqual(detect_settings('10.0.0.1:9080',assigned),{'bind_ip':'10.0.0.1','trusted_cidr':'10.0.0.0/24'})
        self.assertEqual(detect_settings('10.2.3.4:9080',{'10.2.3.4':ipaddress.IPv4Network('10.2.0.0/16')})['trusted_cidr'],'10.2.3.0/24')
        with self.assertRaises(Invalid): detect_settings('10.0.0.2:9080',assigned)

    def test_network_binding(self):
        assigned={'10.0.0.1':self.net}
        self.assertEqual(validate_binding(dict(bind_ip='10.0.0.1',trusted_cidr='10.0.0.0/25'),assigned),('10.0.0.1','10.0.0.0/25'))
        for raw in (dict(bind_ip='10.0.0.2',trusted_cidr='10.0.0.0/24'),dict(bind_ip='10.0.0.1',trusted_cidr='10.0.0.0/16'),dict(bind_ip='10.0.0.1',trusted_cidr='0.0.0.0/0')):
            with self.assertRaises(Invalid): validate_binding(raw,assigned)

    def test_save_network_revision_and_no_service_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            state=Path(folder); conf=state/'settings.json'
            conf.write_text('{"bind_ip":"10.0.0.1","trusted_cidr":"10.0.0.0/24"}')
            revision=worker.network_revision(conf.read_bytes())
            def atomic(path,data,group): path.write_bytes(data)
            request={'network':{'bind_ip':'10.0.0.1','trusted_cidr':'10.0.0.0/25'},'revision':revision}
            with patch.object(worker,'STATE',state),patch.object(worker,'CONF',conf),patch.object(worker,'interfaces',return_value={'10.0.0.1':self.net}),patch.object(worker,'atomic',side_effect=atomic),patch.object(worker,'command') as cmd:
                result=worker.dispatch(json.dumps(request).encode())
                self.assertTrue(result['ok'])
                self.assertEqual(json.loads(conf.read_text()),request['network'])
                with self.assertRaises(Invalid): worker.dispatch(json.dumps(request).encode())
                cmd.assert_not_called()

    def test_public_binds_and_match_requirement(self):
        text='# NONI Gateway preview ONLY\nfrontend http\n    bind 127.0.0.1:18080\nfrontend tls\n    bind 127.0.0.1:18443\n'
        config=worker.cfg_for_public(text,'10.0.0.1').decode()
        self.assertIn('bind 10.0.0.1:80\n',config)
        self.assertIn('bind 10.0.0.1:443\n',config)
        self.assertNotIn('18080',config)
        c={'version':1,'routes':[self.route]}
        manifest={'mode':'lan-test','routes':[self.route],'bind_ip':'10.0.0.1','trusted_cidr':'10.0.0.0/24'}
        worker.require_test_match(c,'10.0.0.1','10.0.0.0/24',manifest)
        with self.assertRaises(Invalid): worker.require_test_match(c,'10.0.0.2','10.0.0.0/24',manifest)
        with self.assertRaises(Invalid): worker.require_test_match({'routes':[]},'10.0.0.1','10.0.0.0/24',manifest)
