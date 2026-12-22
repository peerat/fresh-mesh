from itertools import permutations,product
import unittest

import edge_wire
import fleet_load
import observe_batch as ob
import peer_discovery as discovery
import peer_signals as radio


class Observation(unittest.TestCase):
    radios={n:f'02:00:00:00:00:0{n}' for n in radio.IDS}

    def test_trio(self):
        for flags in product((False,True),repeat=6):
            observations=dict(zip(permutations(radio.IDS,2),flags))
            edges=[(a,b,'wds',100) for (a,b),v in observations.items()
                   if a<b and v and observations[b,a]]
            groups=discovery.plan(radio.IDS,edges)
            centers=[n for n in radio.IDS if sum(n in edge[:2] for edge in edges)==2]
            if not centers:
                self.assertGreater(len(groups),1)
                continue
            group,=groups
            root=min(centers)
            self.assertEqual(group['root'],root)
            for n in radio.IDS:
                self.assertEqual(group['parents'][n],root if root!=n else None)
        with self.assertRaises(ValueError):
            radio.trio_calc(4)

    def test_jobs(self):
        for n in radio.IDS:
            shared=ob.bodies(n,self.radios)
            for name in ('send','read'):
                self.assertEqual(shared[name].count('on-error='),2)
                self.assertIn(edge_wire.TAG,shared[name])
                self.assertIn(radio.TAG,shared[name])
                self.assertNotRegex(shared[name],r'/system ntp|/ip dhcp|/interface mesh port|:global')
            self.assertEqual(shared['read'].count('/ping '),8)
            self.assertNotIn('fmDist',shared['read'])
            changes=ob.changes(n,self.radios)
            undo=ob.changes(n,self.radios,restore=True)
            self.assertTrue(all(c.startswith('/system scheduler ') for c in changes+undo))
            for i in (0,2):
                self.assertIn('disable [find',changes[i])
                self.assertIn('enable [find',undo[i+1])
            self.assertIn(radio.poll(n,self.radios),undo[2])
            self.assertIn(radio.publish(n,self.radios),undo[0])
            self.assertIn(ob.MARKER,edge_wire.query(n))

    def test_load(self):
        lines=['50|1|4']*8+['100|0|7','10|1|4','END']
        result=fleet_load.summarize(lines,10)
        self.assertEqual(result['mean_pct'],51)
        self.assertEqual(result['dhcp_changes'],2)
        self.assertEqual(result['saturated'],1)
        for invalid in (lines[1:],['101|1|2']+lines[1:]):
            with self.assertRaises(ValueError):
                fleet_load.summarize(invalid,10)
        for count in (1,'2',121,True):
            with self.assertRaises(ValueError):
                fleet_load.query(count)
