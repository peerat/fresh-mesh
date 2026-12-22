from unittest import TestCase
from outage import analyze


def log(times):
    return ''.join(f'[{t}] 64 bytes from 192.0.2.1: icmp_seq={t} ttl=63 time=1 ms\n'
                   for t in times)+'15 packets transmitted, 0% packet loss'


class Outage(TestCase):
    def test_gaps(self):
        report=analyze({1:log([2,3,11,12]),2:log(range(1,16)),3:log([1,2,3,9,10,11,14,15])})
        self.assertEqual(report['root_silence_s'],8)
        self.assertEqual(report['nodes'][2]['replies_while_01_silent'],7)
        self.assertEqual(report['nodes'][3]['max_gap_s'],dict(before=1,during=6,after=3))

    def test_ambiguous(self):
        for series in [[1,2,3],[1,7,14],[1,3,2,14]]:
            with self.assertRaises(ValueError):
                analyze({n:log(series) for n in (1,2,3)})

    def test_partial(self):
        from outage import segment
        result=segment(log([1,2,3,9,10,11]))
        self.assertEqual(result['max_interval_s'],6)
        self.assertEqual(result['boundary'],(3,9))
        self.assertEqual(result['received'],6)
