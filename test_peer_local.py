import unittest
from unittest.mock import patch

import peer_local as local
from test_peer_discovery import sample


class Local(unittest.TestCase):
    def setUp(self):
        self.frame = {1:sample(1,[2,3],[2]), 2:sample(2,[1],[1]), 3:sample(3,[1])}
        self.nodes = set(self.frame)
        self.answers = {n:(1,0 if n==1 else 1,120,130) for n in self.nodes}

    def compute(self, final=None):
        def calculate(base,nodes,links,n):
            return self.answers[n], (final or self.frame)[n]
        rows = [dict(role='mesh',id=n) for n in self.nodes]
        with patch.object(local.discovery,'windows',return_value=iter([(self.nodes,(self.frame,)*3)])), \
                patch.object(local,'calculate',side_effect=calculate):
            return local.run(None,rows)

    def test_verified(self):
        result = self.compute()
        self.assertEqual(result['decisions'][2]['medium'],'ethernet')
        self.assertEqual(result['decisions'][3]['medium'],'wds')
        self.assertFalse(result['applied'])

    def test_mismatch(self):
        self.answers[3] = (1,2,120,130)
        with self.assertRaises(ValueError):
            self.compute()

    def test_stale(self):
        for changed in (sample(3,[]),sample(3,[1],age=1),dict(self.frame[3],serial='OTHER')):
            with self.assertRaises(ValueError):
                self.compute(dict(self.frame) | {3:changed})

    def test_disconnected(self):
        f = {n:sample(n,[]) for n in self.nodes}
        with self.assertRaises(ValueError):
            local.checked(self.nodes,[f]*3)

    def test_invalid(self):
        for metric in (True,0,1001,'5; /system reboot'):
            with self.assertRaises(ValueError):
                local.command(self.nodes,[(1,2,'wds',metric)],1)
        with self.assertRaises(ValueError):
            local.command(set(range(1,12)),[],1)

    def test_matrix(self):
        _,links = local.checked(self.nodes,[self.frame]*3)
        cmd = local.command(self.nodes,links,3)
        self.assertIn('fmLinks {0;10;120;10;0;1000000;120;1000000;0}',cmd)
        self.assertIn('fmSelf 2;',cmd)
        self.assertNotIn('/',cmd)
        self.assertNotIn(':global',cmd)

    def test_response(self):
        for raw in (None,'FM|1|2|3','unexpected\nFM|1|0|120|130\n','FM|1|0|120|130\n'):
            with patch.object(local.discovery,'_request',return_value=raw), self.assertRaises(ValueError):
                local.calculate(None,self.nodes,[],1)
