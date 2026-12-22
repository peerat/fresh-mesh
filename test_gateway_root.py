import unittest

import gateway_root as g
import trunk_tree as t


class GatewayRoot(unittest.TestCase):
    mac = '02:11:22:33:44:55'

    def test_validation(self):
        for addr in (None, '01:11:22:33:44:55', '00:00:00:00:00:00',
                     self.mac+'; :put 1', self.mac+'\n', 'ff:ff:ff:ff:ff:ff'):
            with self.assertRaises(ValueError):
                g.install(addr)

    def test_scope(self):
        self.assertNotIn('/interface bridge set', g.worker(self.mac))
        cmd = g.install(self.mac)
        self.assertEqual(cmd.count('/interface bridge set'), 1)
        self.assertIn('priority=$want', cmd)
        self.assertNotRegex(cmd, 'dhcp|firewall|reboot|wireless|/ip |fetch')
        self.assertIn('dynamic=yes and local=no', cmd)
        self.assertIn('from=1 to=3', cmd)
        self.assertIn('interval=1m', cmd)

        self.assertIn(':delay 5s', cmd)
        self.assertIn('$seen!=$pick', cmd)
        self.assertNotIn(':global', cmd)

    def test_all_roots(self):
        for n in t.NODES:
            order = [n] + sorted(set(t.NODES) - {n})
            state = t.solve([], t.PAIRS, order)
            self.assertEqual(state['parents'], {k: None if k == n else n for k in order})
