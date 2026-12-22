import unittest
from star_check import checks, query, report


def samples():
    result = {}
    for n in (1, 2, 3):
        live = n != 3
        parts = ['0'] * (33 if live else 26)
        parts[10] = 'false'
        for i in (16, 17, 18, 19):
            parts[i] = '1'
        parts[24] = '2' if n == 1 else '1'
        if live:
            parts[26:33] = '1 0 2 1 0 0 true'.split()
        if n == 1:
            parts[0] = parts[11] = parts[22] = '1'
        if n == 2:
            parts[23] = '1'
        result[n] = parts + [v for _, v in checks(n).values()]
    return result


class StarChecks(unittest.TestCase):
    def test_read_only(self):
        for n in (1, 2, 3):
            for cmd in query(n).split('; '):
                self.assertTrue(' print count-only' in cmd or cmd.startswith(':put [') or cmd in (':global fmLiveBeat', ':put (([/system resource get uptime] - $fmLiveBeat) < 4s)'))
        self.assertEqual(report(samples())['mode'], 'radio-star-local')

    def test_drift(self):
        for n, i in ((1, 0), (2, 8), (3, 0), (3, 17), (3, -1), (1, -1), (3, 24)):
            data = samples()
            data[n][i] = '9'
            self.assertTrue(report(data)['issues'])

    def test_truncated(self):
        for n in (1, 2, 3):
            data = samples()
            data[n].pop()
            with self.assertRaises(ValueError):
                report(data)
