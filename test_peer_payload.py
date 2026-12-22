import unittest
from peer_payload import fetch, rate, SIZE


class Payload(unittest.TestCase):
    def test_rate(self):
        self.assertEqual(rate(SIZE, 2000000000), 33.55)
        for size, duration in [(1, 50), (SIZE, 0), (SIZE, -1), (SIZE, True)]:
            with self.assertRaises(ValueError):
                rate(size, duration)

    def test_memory_only(self):
        cmd = fetch('10.77.33.249', 32000, 'a'*32)
        self.assertIn('output=none', cmd)
        self.assertIn('http-max-redirect-count=0', cmd)
        self.assertNotIn('dst-path', cmd)

    def test_client(self):
        for addr,port,token in [('10.77.33.11',50000,'a'*32),('10.77.33.250',50000,'a'*32),
                                ('192.168.1.101',50000,'a'*32),('10.77.33.101',80,'a'*32),
                                ('10.77.33.101',50000,'a'*31+';')]:
            with self.assertRaises(ValueError):
                fetch(addr, port, token)

    def test_short_transfer(self):
        self.assertEqual(rate(2097152,1000000000),16.78)
