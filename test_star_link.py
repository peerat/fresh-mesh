import unittest
from star_link import static_link


class StarTest(unittest.TestCase):
    def test_scoped(self):
        for n in (1, 3):
            add, undo = static_link(n, '02:01:02:03:04:05')
            self.assertIn('disabled=yes', add[-2])
            self.assertIn('enable [find', add[-1])
            self.assertIn(f'fresh-wds0{4-n}', undo[0])
            self.assertTrue(all(' and ' in cmd for cmd in undo))
            for cmd in add + undo:
                self.assertNotIn('fresh-wds02', cmd)
                self.assertNotIn('ether', cmd)

    def test_invalid_input(self):
        for mac in ('00:00:00:00:00:00', '01:02:03:04:05:06',
                    '02:01:02:03:04:05; /system reboot', None):
            with self.assertRaises(ValueError):
                static_link(1, mac)
        for node in (True, 2, 4):
            with self.assertRaises(ValueError):
                static_link(node, '02:01:02:03:04:05')
