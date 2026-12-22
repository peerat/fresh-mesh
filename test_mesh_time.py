import unittest
from unittest.mock import patch
import mesh_time as mt
import peer_signals as sg


class Time(unittest.TestCase):
    def test_tree(self):
        self.assertEqual(mt.SOURCES,{1:(2,),2:(),3:(2,1)})
        for n in mt.IDS:
            self.assertEqual(len(mt.configure(n)),len(mt.SOURCES[n])+1+(n in mt.STRATA))
            for p in mt.SOURCES[n]:
                self.assertNotIn(n,mt.SOURCES[p])
                self.assertTrue(any('address='+sg.addr(p) in cmd for cmd in mt.configure(n)))

    def test_rules(self):
        for n in mt.IDS:
            rules=mt.rules(n)
            if n in mt.STRATA:
                self.assertIn('dst-port=123 action=drop',rules[0])
            for cmd in rules:
                self.assertIn('chain=input',cmd)
                if 'action=accept' in cmd:
                    self.assertIn('in-interface=fm-observe',cmd)
                    self.assertIn('dst-address='+sg.addr(n)+' ',cmd)
                    self.assertIn('src-address=198.19.43.',cmd)
            self.assertTrue(all('start-time=startup' in c for c in mt.schedules()))
            for c in sg.jobs(n,{i:f'02:00:00:00:00:0{i}' for i in mt.IDS}):
                self.assertIn('start-time=startup',c)

    def test_clock(self):
        self.assertEqual(mt.set_clock(86401,10800,500),
                         '/system clock set date=1970-01-02 time=03:00:01')
        for arg in ((80,0,80),(80,0,81),(80,60000,1),(80,'0;',1)):
            with self.assertRaises(ValueError):
                mt.set_clock(*arg)

    def test_rollback(self):
        for n in mt.IDS:
            plan=mt.rollback(n,['2026-12-06','2026-12-22'])
            self.assertEqual(sum('start-date=' in c for c in plan),2)
            self.assertFalse(any('clock set' in c or 'wireguard remove' in c for c in plan))
            self.assertEqual(sum('servers remove' in c for c in plan),len(mt.SOURCES[n]))
        with self.assertRaises(ValueError):
            mt.rollback(1,['bad','2026-12-01'])

    def test_status(self):
        rows=[dict(id=i,model='RB951G-2HnD',role='mesh') for i in mt.IDS]
        def answer(_,n,cmd):
            src='' if n==2 else sg.addr(2)
            state='using-local-clock' if n==2 else 'synchronized'
            return f'UNIT{n}\nRB951G-2HnD\n1000000000\n{state}\n{src}\n8\n2\n0|0|0|true|0|0|0|0|0|0|0|0|0|0|0|0\nEND'
        with patch.object(mt.discovery,'_request',side_effect=answer),patch.object(mt.fleet,'registry',return_value=True):
            self.assertTrue(mt.status(None,rows)['expected_sources'])
        with patch.object(mt.discovery,'_request',return_value=None):
            self.assertFalse(mt.status(None,rows)['expected_sources'])
