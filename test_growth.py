import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import field
import fleet
import growth


class Growth(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.rows = json.loads(field.REG.read_text())
        self.known = []
        for n in range(1, 4):
            p = self.device(n, n)
            self.known.append((n,p))
            fleet.registry(self.base,self.rows,fleet.parse(p.read_text())['serial'],n,True)

    def device(self, n, model=3):
        raw = (field.BASE / f'examples/node{model}.txt').read_text()
        raw = raw.replace(f'DEMO000{model}',f'FAKEUNIT{n:03}')
        raw = raw.replace('name=wlan1 type=wlan',f'name=wlan1 type=wlan mac-address=02:11:22:33:44:{n:02X}')
        p = self.base / f'audit{n}.txt'
        p.write_text(raw)
        return p

    def add(self, *p, primary=1, backup=2, stage=True):
        return growth.grow(self.base,growth.inventory(self.base,self.rows),p,
                           primary,backup,self.known,stage=stage)

    def test_batch(self):
        a,b = self.device(4),self.device(5,2)
        preview = self.add(a,b,stage=False)
        self.assertEqual(growth.inventory(self.base,self.rows),self.rows)
        result = self.add(a,b)
        self.assertEqual(result['fingerprint'],preview['fingerprint'])
        self.assertEqual(result['added'],[4,5])
        self.assertEqual([x['ip'] for x in result['nodes']],['10.77.33.14','10.77.33.15'])
        self.assertEqual(len(result['targets']),4)
        self.assertFalse(result['apply'])
        root = self.base / 'private' / result['fingerprint']
        for f in root.iterdir():
            self.assertNotIn('FAKEUNIT',f.read_text())
            if f.suffix == '.rsc':
                self.assertTrue(all(l.startswith(('#',':error ')) for l in f.read_text().splitlines()))
                self.assertNotIn('masquerade',f.read_text())
                self.assertNotIn('/ip dhcp-server add',f.read_text())
        self.assertIn('wds-mode=static-mesh',(root/'FIELD-04.rsc').read_text())
        replay = self.add(b,a)
        self.assertEqual(replay['added'],[])
        self.assertEqual(replay['existing_bundles'],[result['fingerprint']])
        self.assertEqual([x['id'] for x in replay['nodes']],[5,4])
        more = self.add(self.device(6),primary=4,backup=3)
        self.assertEqual(more['parents'][6],4)
        self.assertEqual(more['targets'],['FIELD-03.rsc','FIELD-04.rsc','FIELD-06.rsc'])
        self.assertEqual(field.propose(growth.inventory(self.base,self.rows),'new')['id'],7)

    def test_atomic(self):
        a,b = self.device(4),self.device(5)
        with self.assertRaises(ValueError):
            self.add(a,a)
        b.write_text(b.read_text().replace('44:05','44:04'))
        with self.assertRaises(ValueError):
            self.add(a,b)
        with patch('growth.planner.save',side_effect=OSError):
            with self.assertRaises(OSError):
                self.add(a)
        self.assertEqual(growth.inventory(self.base,self.rows),self.rows)
        self.assertEqual(self.add(a)['added'],[4])

    def test_identity(self):
        a = self.device(4)
        self.add(a)
        rows = growth.inventory(self.base,self.rows)
        serial = fleet.parse(a.read_text())['serial']
        self.assertFalse(fleet.registry(self.base,rows,serial,4))
        for s,n in ((serial,5),('OTHERUNIT',4)):
            with self.assertRaises(ValueError):
                fleet.registry(self.base,rows,s,n,True)
        self.assertTrue(fleet.registry(self.base,rows,serial,4,True))
        self.assertFalse(growth.inventory(self.base,self.rows)[-1]['staged'])
        with self.assertRaises(ValueError):
            self.add(a,primary=2,backup=1)
        a.write_text(a.read_text().replace('44:04','44:FF'))
        with self.assertRaises(ValueError):
            self.add(a)

    def test_full_space(self):
        data = [self.device(n) for n in range(4,90)]
        self.assertEqual(len(self.add(*data)['added']),86)
        with self.assertRaises(ValueError):
            self.add(self.device(90))
        self.assertEqual(len(growth.inventory(self.base,self.rows)),89)

    def test_limits(self):
        with self.assertRaises(ValueError):
            growth.preview(self.rows,[(87,1,2)],[])
        with self.assertRaises(ValueError):
            self.add(self.device(4),primary=1,backup=1)
        with self.assertRaises(ValueError):
            self.add(self.device(5),primary=6)
        self.assertEqual(growth.preview(self.rows,[(86,1,2)],[])['free_ids'],0)
        self.assertEqual(growth.preview(self.rows,[(2,1,2),(2,4,2)],[(1,4)])['parents'][4],2)

    def test_confirm_uses_fresh_address_and_mac(self):
        source = self.device(4)
        self.add(source)
        rows = growth.inventory(self.base,self.rows)
        with self.assertRaises(growth.PlanError):
            growth.validate_binding(self.base,rows,rows[-1],source.read_bytes(),'ether3')
        ready = source.read_bytes().replace(b'192.168.88.3/24 interface=ether3',
                                             b'10.77.33.14/24 interface=field-l2')
        growth.validate_binding(self.base,rows,rows[-1],ready,'ether3')
        with self.assertRaises(growth.PlanError):
            growth.validate_binding(self.base,rows,rows[-1],ready.replace(b'44:04',b'44:FF'),'ether3')
        with self.assertRaises(growth.PlanError):
            growth.validate_binding(self.base,rows,rows[-1],ready,'ether4')
        self.add(self.device(5),primary=4)
        rows = growth.inventory(self.base,self.rows)
        with self.assertRaises(growth.PlanError):
            growth.validate_binding(self.base,rows,rows[-1],ready.replace(b'UNIT004',b'UNIT005')
                                    .replace(b'44:04',b'44:05').replace(b'.14/24',b'.15/24'),'ether3')

    def test_changed_and_duplicate_input(self):
        source = self.device(4)
        self.add(source)
        source.write_text(source.read_text().replace('81.4MiB','65.2MiB'))
        result=self.add(source)
        self.assertFalse(result['added'])
        self.assertIn('изменился',str(result['nodes'][0]['review']))
        source.write_text(source.read_text().replace('FAKEUNIT','DEMO'))
        with self.assertRaises(growth.PlanError):
            self.add(source)
