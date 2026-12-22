import unittest
import wds_watch as w


def row(t,ms=5,**flags):
    s=dict(radio=True,port=True,direct=True,ether1=False,arp=True)
    s.update(flags)
    return dict(t=t,at=t+.1,state=s,ms=[2,3,ms])


class Watch(unittest.TestCase):
    def test_stages(self):
        r=w.review([row(0,None,radio=False,port=False,direct=False,arp=False),
                    row(2,None,port=False,direct=False,arp=False),
                    row(4,None,direct=False,arp=False),row(6,None,arp=False),
                    row(8,None),row(10),row(12)])
        self.assertEqual(r['incidents'],[dict(start=0,interrupted=False,radio=2,
                         port=4,direct=6,arp=8,first_reply=10.1,first_direct=10.1,confirmed=12.1)])
        self.assertTrue(r['direct_confirmed'])

    def test_alternate_does_not_confirm(self):
        r=w.review([row(t,ether1=True,direct=False) for t in (0,2,4)])
        self.assertFalse(r['direct_confirmed'])
        self.assertEqual(r['counts'],{'via_ether1':3})
        self.assertEqual(r['incidents'][0]['first_reply'],.1)

    def test_interruption(self):
        data=[row(0,None),row(2),row(4),row(6)]
        data[2]['ms'][0]=None
        r=w.review(data)
        self.assertFalse(r['direct_confirmed'])
        self.assertTrue(r['incidents'][0]['interrupted'])
        self.assertNotIn('confirmed',r['incidents'][0])
        self.assertEqual(w.review([row(0),row(6)])['counts']['unknown'],1)

    def test_missing_and_invalid(self):
        r=row(0,None)
        r['state']=None
        self.assertFalse(w.review([r])['direct_confirmed'])
        for bad in ([],[row(1),row(0)],[row(0,direct=1)],[row(0,ms=-5)]):
            with self.assertRaises(ValueError):
                w.review(bad)

    def test_query(self):
        q=w.query('02:00:00:00:00:01','02:00:00:00:00:02')
        self.assertNotRegex(q,r' (set|disable|enable|remove|add) ')
        self.assertEqual(w.decode('1 1 1 0 1 55')['cpu'],55)
        with self.assertRaises(ValueError):
            w.decode('1 1 1 0 2 55')
        with self.assertRaises(ValueError):
            w.query('invalid','invalid')

    def test_round_trip(self):
        import json,io
        buf=io.StringIO()
        w.capture(buf,lambda:'1 1 1 0 1 40',lambda n:float(n),count=1)
        result=w.review([json.loads(buf.getvalue())])
        self.assertEqual(result['nodes']['03']['maximum'],3)
        self.assertFalse(result['direct_confirmed'])

    def test_late_reply(self):
        self.assertEqual(w.review([row(0,1001)])['counts'],{'no_reply':1})
