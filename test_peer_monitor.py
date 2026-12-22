import unittest

from peer_monitor import inspect, seconds


def row(t, age):
    def node(*peers):
        return [50, 0, {p: {'uptime': age} for p in peers}]
    return [t, 0, [node('2', '3'), node('1'), node('1')]]


class MonitorTest(unittest.TestCase):
    def test_missing_peer_and_later_return(self):
        missing = row(1, '1m')
        del missing[2][0][2]['3']
        last = row(10, '1m9s')
        last[2][0][2]['3']['uptime'] = '2s'
        result = inspect([row(0, '59s'), missing, last])
        self.assertEqual(result['phases'][0]['max_gap'], 9)
        self.assertEqual(len(result['anomalies']), 1)
        self.assertEqual(result['uptime_drops'][0]['port'], '1-3')

    def test_registration_mismatch(self):
        wrong = row(1, '20s')
        wrong[2][0][1] = 1
        self.assertEqual(inspect([wrong])['anomalies'][0]['registrations'], [1, 0, 0])

    def test_time(self):
        self.assertEqual(seconds('1h3m4s'), 3784)
        with self.assertRaises(ValueError):
            inspect([row(2, '1s'), row(1, '2s')])
