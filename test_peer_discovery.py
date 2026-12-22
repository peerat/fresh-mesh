import unittest
from unittest.mock import patch
from pathlib import Path
import peer_discovery as d


def mac(n):
    return f'02:00:00:00:00:{n:02X}'


def sample(n,peers,wire=(),age=10):
    lines = [f'FIELD-{n:02}',f'UNIT{n:02}','RB951G-2HnD',mac(n),mac(100+n),'1','0','1']
    lines += [f'W|{mac(p)}|-45dBm@54Mbps|50|80|00:00:{age:02}' for p in peers]
    lines += ['FDB']+[f'A mesh=field-l2 type=outsider mac-address={mac(p+100)} on-interface=ether1'
                      for p in wire]+['end']
    return d.decode('\n'.join(lines),n)


class Discovery(unittest.TestCase):
    def test_live_shape(self):
        f={1:sample(1,[2,3],[2]),2:sample(2,[1],[1]),3:sample(3,[1])}
        r=d.infer({1,2,3},[f]*3)
        m,=r['model']
        self.assertEqual(m['root'],1)
        self.assertEqual(m['alternate'],[(1,2,'wds',120)])
        self.assertEqual(m['no_bypass'],[(1,3)])
        self.assertEqual(m['critical_nodes'],[1])
        self.assertFalse(r['applied'])
        self.assertEqual(len(d.without([m],[1])['model']),2)

    def test_unknown_unstable(self):
        f={1:sample(1,[2,4]),2:sample(2,[])}
        r=d.infer({1,2,3},[f]*3)
        self.assertEqual((r['unknown'],r['missing']),(1,[3]))
        self.assertEqual(r['excluded'][0][-1],'one_way')
        g={1:sample(1,[2]),2:sample(2,[1])}
        self.assertEqual(d.infer({1,2},[f,g,g])['excluded'][0][-1],'unstable')
        h={1:sample(1,[2],age=1),2:g[2]}
        self.assertEqual(d.infer({1,2},[g,h,h])['excluded'][0][-1],'reconnected')
        g[2]['wlan']=mac(1)
        with self.assertRaises(ValueError):
            d.infer({1,2},[g]*3)

    def test_worst_end(self):
        f={1:sample(1,[2]),2:sample(2,[1])}
        f[2]['radio'][mac(1)]=(-76,15,50,25)
        self.assertEqual(d.infer({1,2},[f]*3)['model'][0]['radius'],202)
        f[1]['radio'][mac(2)]=(-30,30,None,25)
        self.assertEqual(d.infer({1,2},[f]*3)['excluded'][0][-1],'metrics')

    def test_no_invented_segment(self):
        f={1:sample(1,[],[2,3]),2:sample(2,[],[1]),3:sample(3,[],[1])}
        r=d.infer({1,2,3},[f]*3)
        self.assertEqual(len(r['model']),3)
        self.assertEqual(r['ambiguous_ports'],[(1,'ether1')])

    def test_scale(self):
        for size in (3,5,10,20,50,89):
            ids=set(range(1,size+1))
            chain=[(n,n+1,'wds',100) for n in range(1,size)]
            tree,=d.plan(ids,chain)
            self.assertEqual(tree['root'],(size+1)//2)
            self.assertEqual(len(tree['critical_nodes']),size-2)
            self.assertEqual(len(tree['no_bypass']),size-1)
            ring,=d.plan(ids,chain+[(1,size,'wds',100)])
            self.assertEqual(ring['critical_nodes'],[])
            self.assertEqual(ring['no_bypass'],[])
            self.assertEqual(len(ring['forwarding']),size-1)
            self.assertEqual(len(d.without([ring],[1])['model']),1)

    def test_sliding(self):
        roster=[dict(id=i,model='RB951G-2HnD',role='mesh') for i in (1,2)]
        with patch.object(d,'read',side_effect=lambda base,n:sample(n,[3-n])), \
             patch.object(d.fleet,'registry',return_value=True),patch.object(d.time,'sleep'):
            r=list(d.watch(Path('.'),roster,3,2))
            self.assertEqual(len(r),2)
            self.assertEqual(r[0]['model'],r[1]['model'])

    def test_input(self):
        with self.assertRaises(ValueError):
            d.decode('FIELD-01\nBAD',1)
        with self.assertRaises(ValueError):
            d.plan({1,2},[(1,2,'wds',1)]*2)
        self.assertNotRegex(d.query(),r' (add|set|disable|enable|remove|scan) ')

    def test_moving_topology(self):
        data=dict(bridges=[[3,1],[5,2],[9,3]],frames=[
            dict(seen=[[3,5,10],[5,3,15],[5,9,10],[9,5,15]]),
            dict(seen=[[3,5,10],[5,3,15],[5,9,10],[9,5,15]],loss=[[5,9]]),
            dict(seen=[[3,9,10],[9,3,10]],down=[5])])
        a,b,c=d.optimize(data)['frames']
        self.assertEqual(a['optimized'][0]['root'],5)
        self.assertEqual(a['optimized'][0]['radius'],15)
        self.assertEqual(len(b['optimized']),2)
        self.assertEqual(c['optimized'][0]['nodes'],[3,9])
