import json
from pathlib import Path
import unittest

import peer
import peer_check
from peer_tree import converge
from test_peer_check import sample


class Adaptive(unittest.TestCase):
    def test_asymmetry(self):
        data=json.loads(Path(__file__).with_name('examples').joinpath('adaptive.json').read_text())
        frames=peer.simulate(data)['frames']
        self.assertEqual([f['parents'][3] for f in frames],[1,2,2,1])
        self.assertEqual([f['costs'][3] for f in frames],[70,110,55,70])
        data['directional']=False
        self.assertEqual(peer.simulate(data)['frames'][1]['parents'][3],1)
        data['directional']='false'
        with self.assertRaises(ValueError):
            peer.simulate(data)

    def test_reject_bad_costs(self):
        for edge in [(1,2,50),(1,2,50,0),(1,2,True,50),(1,2,50,False)]:
            with self.assertRaises(ValueError):
                converge({1:2,2:1},[edge],directional=True)

    def test_monitor(self):
        bridges,ports=sample((1,2,3))
        links=[(1,2),(1,3),(2,3)]
        ports[1,2]=ports[1,2].replace('cost: 100','cost: 130')
        peer_check.check(bridges,ports,links,adaptive=True)
        with self.assertRaises(ValueError):
            peer_check.check(bridges,ports,links)
        ports[1,2]=ports[1,2].replace('cost: 130','cost: 151')
        with self.assertRaises(ValueError):
            peer_check.check(bridges,ports,links,adaptive=True)

    def test_all_directions_and_failures(self):
        from itertools import product
        # Все варианты высокой и низкой стоимости каждого конца треугольника.
        nodes={1:10,2:20,3:30}
        edges=[(1,2),(1,3),(2,3)]
        for values in product((50,150),repeat=6):
            graph=[(i,j,values[2*k],values[2*k+1]) for k,(i,j) in enumerate(edges)]
            for cut in [None,0,1,2]:
                links=[e for k,e in enumerate(graph) if k!=cut]
                tree=converge(nodes,links,directional=True)
                direct={(i,j):a for i,j,a,b in links}
                direct.update({(j,i):b for i,j,a,b in links})
                self.assertEqual(len(tree['forwarding']),2)
                for src,other in ((2,3),(3,2)):
                    via=direct.get((src,other),999)+direct.get((other,1),999)
                    expected=min(direct.get((src,1),999),via)
                    self.assertEqual(tree['costs'][src],expected)
                    self.assertEqual(tree['parents'][src],other if via < direct.get((src,1),999) else 1)
