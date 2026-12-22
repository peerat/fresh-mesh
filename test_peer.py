import json
import tempfile
import unittest
from pathlib import Path

import field
import fleet
import peer
import peer_profile
from test_mesh_status import response


class Visibility(unittest.TestCase):
    def test_example(self):
        frames = peer.simulate(json.loads((field.BASE/'examples/peer.json').read_text()))['frames']
        self.assertEqual(frames[0]['one_way'], [(12,9)])
        self.assertEqual(frames[0]['parents'][2],4)
        self.assertEqual(frames[1]['parents'][2],9)
        self.assertEqual(frames[1]['parents'][12],9)
        self.assertEqual(frames[2]['components'],[[2,9],[4,12]])
        self.assertEqual(frames[3]['components'],[[2,4,9,12]])
        self.assertEqual(set(frames[3]['roots'].values()),{4})

    def test_arbitrary_and_incomplete(self):
        nodes={5:80,32:10,6:20}
        links=[[5,32,11],[32,5,25],[32,6,1],[6,32,1]]
        self.assertEqual(peer.calculate(nodes,links)['costs'][5],25)
        self.assertEqual(peer.calculate(nodes,links,losses=[[32,5]])['components'],[[5],[6,32]])
        self.assertEqual(peer.calculate(nodes,[],down=[5,32,6])['components'],[])
        for bad in ([[5,5,1]],[[1,32,1]],[[5,6,True]],links+links):
            with self.assertRaises(ValueError):
                peer.calculate(nodes,bad)

    def test_registered(self):
        with tempfile.TemporaryDirectory() as d:
            base=Path(d)
            rows=json.loads(field.REG.read_text())
            for n in range(1,4):
                fleet.registry(base,rows,f'UNIT{n:02}',n,True)
            data=[response(1,[3]),response(2,[3]),response(3,[1,2])]
            self.assertEqual(peer.observed(base,rows,data)['parents'][2],3)
            check=peer.observed(base,rows,[response(1,[2,3]),response(3,[])])
            self.assertEqual(check['unknown'],{1:1})
            self.assertEqual(check['one_way'],[(1,3)])
            self.assertEqual(check['missing'],[2])
            with self.assertRaises(ValueError):
                peer.observed(base,rows,data+data)

    def test_profile_without_parent(self):
        with tempfile.TemporaryDirectory() as d:
            base=Path(d)
            model='RB951G-2HnD'
            rows=[dict(id=n,model=model,driver='wireless',role='mesh',poe_out=None) for n in [4,7]]
            known=[]
            for n in [4,7,9]:
                data=(field.BASE/'examples/node3.txt').read_text().replace('DEMO0003',f'UNIT{n:02}')
                data=data.replace('wlan1 type=wlan',f'wlan1 type=wlan mac-address=02:AA:00:00:00:0{n}')
                p=base/f'snapshot{n}'
                p.write_text(data)
                if n!=9:
                    known.append((n,p))
                    fleet.registry(base,rows,f'UNIT{n:02}',n,True)
            report=peer_profile.draft(base,rows,known,[p])
            dynamic=peer_profile.draft(base,rows,known,[p],adaptive=True)
            self.assertNotEqual(dynamic['fingerprint'],report['fingerprint'])
            folder=base/'private'/dynamic['fingerprint']
            self.assertEqual(json.loads((folder/'manifest.json').read_text())['wds_cost_range'], [50,150])
            self.assertIn('wds-cost-range=50-150',(folder/'FIELD-04.rsc').read_text())
            self.assertFalse(report['apply'])
            self.assertEqual(report['ids'],[1,4,7])
            self.assertEqual(report['provisional'],[1])
            self.assertEqual(report,peer_profile.draft(base,rows,known,[p]))
            for path in (base/'private'/report['fingerprint']).glob('*.rsc'):
                text=path.read_text()
                self.assertTrue(all(x.startswith(('#',':error ')) for x in text.splitlines()))
                self.assertEqual(text.count('access-list add'),2)
                self.assertIn('protocol-mode=rstp',text)
                self.assertIn('wds-mode=dynamic-mesh',text)
                self.assertIn('wds-default-cost=100 wds-cost-range=100-100',text)
                self.assertNotRegex(text,r'ether5|/interface mesh|dhcp-server|password|UNIT0|scheduler')
            with self.assertRaises(ValueError):
                peer_profile.draft(base,rows,known,[p,p])
