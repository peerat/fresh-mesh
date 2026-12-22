import unittest
from stability import report, latency
from peer_payload import SIZE


LOG = """[12.1] 64 bytes from 192.0.2.1: icmp_seq=1 ttl=64 time=1.2 ms
[12.3] From 192.0.2.2 icmp_seq=2 Destination Host Unreachable
[12.9] 64 bytes from 192.0.2.1: icmp_seq=3 ttl=64 time=105 ms
3 packets transmitted, 2 received, 33% packet loss"""
LOAD = dict(start=12.4,end=13.5,node=1,bytes=SIZE,nanos=1000000000)


class Stability(unittest.TestCase):
    def test_loss(self):
        result=report(LOG,[LOAD])
        self.assertEqual(result['lost'],1)
        self.assertEqual(result['longest_gap'],.8)
        self.assertEqual(result['loaded_ms']['median'],105)
        self.assertEqual(result['idle_ms']['median'],1.2)
        self.assertEqual(result['median_mbps'],{1:67.11})

    def test_percentile(self):
        self.assertEqual(latency(range(1,101))['p95'],95)
        self.assertIsNone(latency([]))

    def test_overlapping(self):
        with self.assertRaises(ValueError):
            report(LOG,[LOAD,LOAD])
