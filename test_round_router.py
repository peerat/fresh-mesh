import unittest
from dataclasses import replace
from radio_round import Plan
import round_router as rr


class Executor(unittest.TestCase):
    def setUp(self):
        self.plan = Plan(7, tuple((i, str(i)*64, 'b'*64) for i in rr.MEMBERS), 2412)
        self.keys = {i:str(i)*43+'=' for i in rr.MEMBERS}

    def test_tunnel(self):
        for n in rr.MEMBERS:
            rules = '\n'.join(rr.underlay(n))
            self.assertEqual(rules.count('chain=forward'), 2)
            self.assertIn('in-interface=!fmtrial', rules)
            peers = rr.peers(n, self.keys)
            self.assertEqual(len(peers), 2)
            for peer, cmd in zip(sorted(self.plan.ids-{n}), peers):
                self.assertEqual(cmd.count('/32'), 4)
                for phase in range(4):
                    self.assertIn(rr.addr(peer,phase)+'/32', cmd)
        for bad in ('X'*44, self.keys[2], '"'):
            with self.assertRaises(ValueError):
                rr.peers(1, {**self.keys,1:bad})

    def test_local_guard(self):
        for node in rr.MEMBERS:
            scripts, commands, arm = rr.executor(self.plan, node)
            self.assertEqual(len(commands), 3)
            self.assertTrue(all(self.plan.digest in c for c in commands))
            self.assertIn('start-time=startup interval=0s',commands[0])
            self.assertIn('interval=1s',commands[1])
            self.assertIn('interval=2s',commands[2])
            for label in ('boot','guard'):
                self.assertIn('set wlan1 frequency=2462', scripts[label])
                self.assertNotIn('/ping', scripts[label])
            self.assertIn('>= 45s', scripts['guard'])
            self.assertIn('closed',arm)
            self.assertNotIn('frequency=',arm)
            worker = scripts['work']
            self.assertEqual(worker.count('set wlan1 frequency=2412'),1)
            for peer in self.plan.ids-{node}:
                for phase in (1,2,3):
                    self.assertIn(rr.ping(node,peer,phase),worker)
            for check in ('ether5','wds=no','regulatory-domain','tx-power-mode','20mhz'):
                self.assertIn(check, worker)
                self.assertIn(check, scripts['guard'])
        with self.assertRaises(ValueError):
            rr.executor(replace(self.plan, members=self.plan.members[:2]),1)
