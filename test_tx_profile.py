import unittest

from tx_profile import RATES, EXTRA, trial, powers


class PowerTable(unittest.TestCase):
    def setUp(self):
        self.monitor = 'channel: 2462/20/gn\n' + ' '.join(
            f'{rate}:24(24/27)' for rate in RATES[:-1]) + ' HT20-7:20(20/23)'
        self.saved = ';'.join(k+':17' for k in RATES+EXTRA)

    def test_step(self):
        target, table, commands = trial(self.monitor, self.saved)
        self.assertEqual(target['HT20-7'], 18)
        self.assertEqual(target['1Mbps'], 22)
        self.assertIn('HT40-7:17', table)
        self.assertTrue(commands[2].endswith('=default'))
        self.assertTrue(commands[3].endswith(self.saved.replace(';',',')))

    def test_refuse(self):
        for value in ('', self.monitor.replace('2462','2412'), self.monitor[:-5],
                      self.monitor.replace('24(24/27)','0(0/0)'),
                      self.monitor.replace('20(20/23)','20(21/23)')):
            with self.assertRaises(ValueError):
                powers(value)
        with self.assertRaises(ValueError):
            trial(self.monitor, self.saved.replace('17','12'))

    def test_source_and_target(self):
        from tx_profile import probe
        for node in (2,3):
            host, cmd = probe(1, node)
            self.assertEqual(host, 1)
            self.assertIn('src-address=198.18.0.1', cmd)
            self.assertIn(f'address=198.18.0.{node} ',cmd)
            with self.assertRaises(ValueError):
                probe(node, node)

    def test_authorization(self):
        from tx_profile import authorize
        from test_radio_policy import sample
        windows = [dict(sample(t),received={2:40,3:40}) for t in (1,70)]
        def decision():
            return authorize(windows,self.monitor,self.saved, manual_supported=True)
        self.assertIsNone(authorize(windows,self.monitor,self.saved))
        self.assertIsNotNone(decision())
        windows[0]['received'][2] = 39
        self.assertIsNone(decision())
        windows[0]['received'][2] = 40
        windows[1]['radio']['links']['3-1']['signal-strength']['low'] = -78
        self.assertIsNone(decision())

    def test_fixed_pair(self):
        from tx_profile import fixed_pair, verify_fixed
        self.assertEqual([cmd.split('=')[-1] for cmd in fixed_pair(self.monitor)],['20','18'])
        with self.assertRaises(ValueError):
            fixed_pair(self.monitor.replace('20(20/23)','19(19/22)'))
        with self.assertRaises(ValueError):
            verify_fixed(self.monitor,20)
        verify_fixed(self.monitor.replace('24(24/27)','20(20/23)'),20)
