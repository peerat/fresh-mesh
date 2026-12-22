import json
import tempfile
import unittest
from pathlib import Path

import field
import fleet
import mesh_status


def response(n, peers):
    mac = lambda p: f'02:00:00:00:00:{p:02X}'
    return [f'FIELD-{n:02}', f'UNIT{n:02}', mac(n), str(len(peers)), '2' if n==2 else '0',
            '0','0','0',str(int(n==1)),'3','1','0', *map(mac,peers), 'end']


class Status(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.rows = json.loads(field.REG.read_text())
        self.rows.append(dict(self.rows[2], id=4, primary=3, backup=2))
        for n in range(1,5):
            fleet.registry(self.base,self.rows,f'UNIT{n:02}',n,True)

    def report(self, paths):
        return mesh_status.report(self.base,self.rows,[response(n,p) for n,p in paths.items()])

    def test_working(self):
        live=self.report({4:[3],2:[1],3:[1,4],1:[2,3]})
        self.assertEqual(live['issues'],[])
        self.assertEqual(live['parents'][4],3)
        self.assertEqual(self.report({1:[2,3],2:[1,4],3:[1],4:[2]})['reserve'],[4])

    def test_loops_and_loss(self):
        for paths in ({1:[2,3],2:[1,4],3:[1,4],4:[3,2]},
                      {1:[2,3],2:[1],3:[1],4:[3]},
                      {1:[2,3],2:[1],3:[1]},
                      {1:[2,3,4],2:[1],3:[1],4:[1]}):
            self.assertEqual(self.report(paths)['mode'],'check')

    def test_invalid(self):
        one=response(1,[2,3])
        for bad in (one[:-1],one+['more'],[one[0],'NEWBOARD',*one[2:]]):
            with self.assertRaises(ValueError):
                mesh_status.report(self.base,self.rows,[bad])
        with self.assertRaises(ValueError):
            mesh_status.report(self.base,self.rows,[one,one])
