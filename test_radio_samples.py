import unittest
from radio_samples import report


def snapshot(t, age):
    node = dict(cpu=10, noise=-95, channel='2462/20', peers={})
    first = dict(node, peers={'3': {'uptime': age, 'signal-strength': '-31dBm'}})
    return [t, 0.1, [first, {'error': 'timeout'}, node]]


class RadioSamples(unittest.TestCase):
    def test_separate_collection_errors(self):
        result = report([snapshot(0, '1m'), snapshot(2, '1s')])
        self.assertEqual(result['nodes'][2]['errors'], 2)
        self.assertEqual(result['links']['2-1']['missing'], 0)
        self.assertEqual(result['links']['1-2']['missing'], 2)
        self.assertEqual(result['links']['1-3']['uptime_drops'], 1)
        self.assertEqual(result['links']['1-3']['signal-strength']['median'], -31)
        self.assertIsNone(result['links']['1-3']['tx-ccq'])

    def test_bad_input(self):
        for data in ([], [snapshot(2, '3s'), snapshot(1, '4s')]):
            with self.assertRaises(ValueError):
                report(data)
