import json
import unittest
from itertools import product
from pathlib import Path
from unittest.mock import patch

import edge_shadow as s
from peer_edge import Report, Window, proposal, simulate

IDS = (2, 4, 7, 9, 12)
EMPTY = [Report(i, False, False, False) for i in IDS]


class Edge(unittest.TestCase):
    def test_all_uplinks_and_centers(self):
        for flags in product((False, True), repeat=len(IDS)):
            reports = [Report(n,f,False,False) for n,f in zip(IDS,flags)]
            links = [n for n,f in zip(IDS,flags) if f]
            want = (('local',4) if not links else ('external',links[0])
                    if len(links)==1 else ('conflict',None))
            for root in IDS:
                self.assertEqual(proposal(IDS,4,root,reports[::-1]),want)

    def test_no_unanimity(self):
        for rows in (EMPTY[:-1], EMPTY+[EMPTY[0]], EMPTY[1:]+[Report(8,False,False,False)],
                     EMPTY[1:]+[Report(2,0,False,False)]):
            self.assertEqual(proposal(IDS,4,9,rows),('incomplete',None))
        self.assertEqual(proposal([7],7,7,[EMPTY[2]]),('isolated',None))
        self.assertEqual(proposal(IDS,4,None,EMPTY),('isolated',None))

    def test_barrier(self):
        w = Window(IDS,4)
        for t,rows,want in [
            (1, [Report(2,False,True,False)]+EMPTY[1:], 'close-first'),
            (2, EMPTY,'confirm'), (4, EMPTY,'confirm'), (5, EMPTY,'candidate'),
            (6, EMPTY[:-1],'hold'), (7,EMPTY,'confirm')]:
            self.assertEqual(w.step(t,2,rows,())['phase'],want)
        with self.assertRaises(ValueError):
            w.step(7,2,EMPTY,())
        self.assertEqual(w.step(8,2,EMPTY,())['phase'],'confirm')
        self.assertEqual(w.step(9,2,EMPTY,('new',))['phase'],'confirm')
        self.assertEqual(w.step(10,9,EMPTY,('new',))['phase'],'confirm')

    def test_scenario(self):
        out=simulate(json.loads((Path(__file__).parent/'examples/peer-edge.json').read_text()))
        self.assertEqual([x['phase'] for x in out],
            'confirm matching close-first confirm candidate matching hold hold confirm candidate matching close-first confirm candidate matching'.split())
        self.assertEqual((out[0]['center'],out[-1]['center'],out[-1]['target']),(7,9,4))
        self.assertFalse(any(x['applied'] for x in out))

    def test_query(self):
        self.assertEqual([v for _,v in s.cases()],
            ['V|0|1','V|1|3','V|1|2','V|2|0','V|1|1','V|2|0','V|2|0','V|3|0'])
        for cmd in [s.query(), s.query({1:True,2:False,3:False},2)]:
            self.assertNotRegex(cmd,r'\s(?:add|remove|enable|disable|set|reset|run)\b')
        for bad in ({1:True,2:False,3:1},{1:True,2:False,'x':False}):
            with self.assertRaises(ValueError):
                s.ballot(bad,1,2)

    def test_shadow_errors(self):
        rows=[dict(id=n,role='mesh') for n in s.IDS]
        def frame(*args):
            return dict(state='ok',root=1,edges=[])
        for fault in ('different-votes','transition','missing-or-invalid-report','ok'):
            def parse(base,rows,n,raw,voting):
                if fault=='missing-or-invalid-report' and n==2:
                    raise ValueError()
                link=fault=='transition' and n==3 and voting
                return Report(n,link,n==1,False),('V|1|2' if n==2 and fault=='different-votes' else 'V|0|1')
            with patch.object(s.health,'read',frame), patch.object(s.discovery,'_request',return_value='data'), \
                    patch.object(s,'parse',parse), patch.object(s.time,'sleep'), \
                    patch.object(s.health,'compare',return_value=dict(consistent=True)):
                out=s.run(None,rows)
            self.assertFalse(out['applied'])
            self.assertEqual(out.get('reason','ok'),fault)
            self.assertEqual(out['phase'],'matching' if fault=='ok' else 'hold')
