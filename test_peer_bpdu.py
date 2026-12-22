import unittest

from peer_bpdu import check_pair


ROOT = """status: in-bridge
role: root-port
edge-port: no
sending-rstp: yes
learning: yes
forwarding: yes
actual-path-cost: 100
tx-rx-bpdu: 2/19"""
OTHER = ROOT.replace('root-port', 'designated-port')


class Pair(unittest.TestCase):
    def test_pair(self):
        check_pair(ROOT, OTHER)
        check_pair(OTHER, ROOT)

    def test_reject(self):
        for bad in (ROOT, '', OTHER + '\n' + OTHER, OTHER.replace('no', 'yes'),
                    OTHER.replace('100', '10'), OTHER.replace('2/19', '0/5'),
                    OTHER.replace('2/19', '5/0'), OTHER.replace('2/19', '2/19 2/19')):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                check_pair(ROOT, bad)
