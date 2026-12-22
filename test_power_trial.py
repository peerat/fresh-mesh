import unittest

from power_trial import interval


def snapshot(t, mode='default'):
    return [t, 0.5, [dict(mode=mode, production=0, channel='2462/20/gn(27dBm)',
                          noise=-95, cpu=10, peers={}) for _ in range(3)]]


class PowerTrial(unittest.TestCase):
    def test_ignore_transition(self):
        rows = [snapshot(1), snapshot(2, 'all-rates-fixed'), snapshot(3)]
        data = interval(rows, 1.4, 3.1, 'all-rates-fixed')
        self.assertEqual(data['count'], 1)
        self.assertEqual(data['links']['1-2']['missing'], 1)

    def test_mixed_power(self):
        row = snapshot(2)
        row[2][1]['mode'] = 'all-rates-fixed'
        with self.assertRaises(ValueError):
            interval([row], 1, 3, 'default')

    def test_wrong_channel_or_wds(self):
        for key, value in [('channel', '2412/20/gn'), ('production', 1)]:
            row = snapshot(2)
            row[2][0][key] = value
            with self.assertRaises(ValueError):
                interval([row], 1, 3, 'default')

    def test_missing_window(self):
        with self.assertRaises(ValueError):
            interval([snapshot(1)], 3, 5, 'default')
