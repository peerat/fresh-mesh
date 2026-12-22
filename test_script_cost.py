import unittest
from unittest.mock import patch
import script_cost as cost


class Cost(unittest.TestCase):
    def test_read_only(self):
        for n in cost.IDS:
            cmd = cost.query(n, 3)
            self.assertEqual(cmd.count('[:parse $fmText]'), len(cost.schedule(n)))
            self.assertNotIn('$fmUnused', cmd)
            self.assertNotRegex(cmd, r' (set|enable|disable|remove|add) |/ping|:execute')
            self.assertNotIn('; /system script run', cmd)
        for value in (False, 2, 10, '3'):
            with self.assertRaises(ValueError):
                cost.query(1, value)

    def test_series(self):
        rows = [f'{name}|23|{val}' for name in cost.schedule(1)
                for val in (1000000,9000000,3000000)] + ['END']
        stats = cost.summarize(1, rows, 3)
        self.assertEqual(stats['FM-clock-v2']['weighted_ms_per_s'], .6)
        self.assertEqual(stats['fresh-edge-v1']['median_ms'], 3)
        for bad in (rows[:-1], rows[::-1], ['oops']+rows[1:],
                    [rows[0].replace('23','12')]+rows[1:]):
            with self.assertRaises(ValueError):
                cost.summarize(1, bad, 3)

    @patch('script_cost._request', return_value='secret\nwrong\n')
    def test_identity(self, request):
        rows = [dict(id=n, role='mesh', model=next(iter(cost.fleet.PROFILES))) for n in cost.IDS]
        report = cost.run(None, rows, 3)
        self.assertFalse(report['complete'])
        self.assertNotIn('secret', str(report))
