import unittest
from peer_loss import measure


SERIES = """0 198.18.0.2 1400 64 1ms2us
sent=1 received=1 packet-loss=0%
1 198.18.0.2 timeout
2 198.18.0.2 timeout
3 198.18.0.2 1400 64 1ms
4 198.18.0.2 timeout
sent=5 received=2 packet-loss=60%
2"""


class Loss(unittest.TestCase):
    def test_bursts(self):
        self.assertEqual(measure(SERIES), dict(sent=5, received=2, lost=3, bursts=2, longest=2))

    def test_incomplete_or_ambiguous(self):
        for bad in [SERIES[:-1], SERIES.replace('1 198', '0 198'),
                    SERIES.replace('timeout', 'unreachable'), SERIES.replace('sent=5', 'sent=4'),
                    SERIES.replace('.2 ', '.3 ', 1)]:
            with self.assertRaises(ValueError):
                measure(bad)

    def test_router_error_is_not_echo(self):
        for status in ('host unre...', 'host unreachable'):
            log = SERIES.replace('1 198.18.0.2 timeout', '1 198.18.0.1 576 64 2ms ' + status)
            self.assertEqual(measure(log), measure(SERIES))
            with self.assertRaises(ValueError):
                measure(log.replace('received=2', 'received=3')[:-1] + '3')
