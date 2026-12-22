import unittest

import uplink_root as u


class Uplink(unittest.TestCase):
    def test_only_one_writer(self):
        alert, replace = u.migration()
        self.assertIn('alert add interface=br-fm-trunks', alert)
        self.assertIn('alert-timeout=3m', alert)
        self.assertIn('scheduler set [find where name=FM-root-v1 and comment=FM-root-v1]', replace)
        self.assertNotIn('scheduler add', replace)
        self.assertIn('name=FM-root-v2', replace)
        self.assertNotRegex(alert + replace, r'/ip dhcp-client|/ip address|/ip route|/ip firewall|/interface bridge port|reboot|fetch')

    def test_no_static_binding(self):
        for active in (False, True):
            body = u.worker(active=active)
            self.assertNotRegex(body, r'([A-Fa-f0-9]{2}:){5}|\d+\.\d+\.\d+\.\d+')
            self.assertIn('unknown-server', body)
            self.assertIn('[:len $servers]=1', body)
            self.assertIn('dynamic=yes and local=no', body)
            self.assertIn('($prev!=$id)', body)
            self.assertIn('($seen!=$pick)', body)
            self.assertIn('from=1 to=3', body)
            self.assertEqual('/interface bridge set' in body, active)
            self.assertIn('($p="ether2") || ($p="ether3") || ($p="ether4")', body)
