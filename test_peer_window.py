import unittest
from pathlib import Path
from peer_window import rtt_us, summarize, window


def ping(rows):
    replies = sum(t is not None for t in rows)
    lines = [f'{i} 198.18.0.2 ' + ('1400 64 ' + t if t else 'timeout')
             for i, t in enumerate(rows)]
    return '\n'.join(lines + [f'sent={len(rows)} received={replies} packet-loss=', str(replies)])


class WindowTest(unittest.TestCase):
    def test_units(self):
        self.assertEqual(rtt_us('1s3ms72us'), 1003072)
        self.assertEqual(rtt_us('1ms'), 1000)
        for invalid in ('', '1ms1ms', '2', 'ms'):
            with self.assertRaises(ValueError):
                rtt_us(invalid)

    def test_bursts_end_at_series_boundary(self):
        results = summarize([ping(['1ms'] * 19 + [None]), ping([None, None, '8ms'])])
        self.assertEqual(results, dict(sent=23, received=20, longest=2, p95_ms=1))

    def test_no_responses(self):
        self.assertIsNone(summarize([ping([None])])['p95_ms'])

    def test_mixed_or_duplicate_runs(self):
        for labels in (['star1', 'star1'], ['star1', 'fixed1'], []):
            with self.assertRaises(ValueError):
                window(Path('.'), labels)
