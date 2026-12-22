import unittest
from dataclasses import replace
from itertools import permutations, product

from edge_handoff import Participant, Round, POOL, WINDOW, exercise
from edge_lease_audit import parse, query

IDS = (1,2,3)
FIRST = Round(1,1,((1,1),(2,1),(3,1)),1,())


def fresh():
    return {n:Participant(n,1,IDS,occupied=[]) for n in IDS}


def prepare(nodes,request,at=0):
    return [p.prepare(request,request,at,closed=p.active is None or not request.renew)
            for p in nodes.values()]


class Transfer(unittest.TestCase):
    def test_sequence(self):
        self.assertFalse(exercise()['applied'])

    def test_every_target_and_delivery(self):
        for center,links in product(IDS,[(),(1,),(2,),(3,)]):
            request=replace(FIRST,center=center,links=links)
            for order,mask in product(permutations(IDS),product((True,False),repeat=3)):
                nodes=fresh()
                votes=prepare(nodes,request)
                arrived=[votes[i-1] for i in order if mask[i-1]]
                for n,p in nodes.items():
                    self.assertEqual(p.commit(request,arrived,request,1),
                                     all(mask) and n==request.role[1])
                self.assertLessEqual(sum(p.active is not None for p in nodes.values()),1)

    def test_interleavings_at_handoff(self):
        # Каждый из трёх ответов нового раунда может опередить старый commit.
        for dest in [replace(FIRST,number=2,center=3),replace(FIRST,number=2,links=(2,))]:
            for order,failed in product(permutations((*IDS,'old','new')),[None,*IDS]):
                nodes=fresh()
                old=prepare(nodes,FIRST)
                collected=[]
                for at,event in enumerate(order,1):
                    if event=='old':
                        nodes[1].commit(FIRST,old,FIRST,at)
                    elif event=='new':
                        nodes[dest.role[1]].commit(dest,collected,dest,at)
                    else:
                        vote=nodes[event].prepare(dest,dest,at,closed=event!=failed)
                        if vote:
                            collected.append(vote)
                    self.assertLessEqual(sum(p.active is not None for p in nodes.values()),1)
                target=nodes[dest.role[1]]
                target.commit(dest,collected,dest,6)
                self.assertEqual(target.active,dest.role if failed is None else None)
                self.assertLessEqual(sum(p.active is not None for p in nodes.values()),1)

    def test_newer_closure_fences_delayed_commit(self):
        nodes=fresh()
        early=prepare(nodes,FIRST)
        new=replace(FIRST,number=2,center=3)
        later=prepare(nodes,new,1)
        self.assertFalse(nodes[1].commit(FIRST,early,FIRST,2))
        self.assertTrue(nodes[3].commit(new,later,new,2))
        self.assertIsNone(nodes[1].prepare(FIRST,FIRST,3,closed=True))
        self.assertFalse(nodes[1].commit(FIRST,early,FIRST,3))

    def test_conflicting_coordinator_in_same_round(self):
        nodes=fresh()
        votes=prepare(nodes,FIRST)
        other=replace(FIRST,center=3)
        self.assertIsNone(nodes[1].prepare(other,other,1,closed=True))
        self.assertFalse(nodes[1].commit(FIRST,votes,FIRST,2))
        self.assertFalse(nodes[3].commit(other,votes,other,2))

    def test_reboot_and_membership(self):
        nodes=fresh()
        votes=prepare(nodes,FIRST)
        restarted=Participant(1,2,IDS)
        self.assertIsNone(restarted.prepare(FIRST,FIRST,1,closed=True))
        self.assertFalse(restarted.commit(FIRST,votes,FIRST,2))
        for changed in (replace(FIRST,generation=2),replace(FIRST,boots=FIRST.boots[:2]),
                        replace(FIRST,boots=((1,1),(2,1),(3,2)))):
            self.assertFalse(nodes[1].commit(FIRST,votes,changed,3))

    def test_missing_or_false_ack(self):
        nodes=fresh()
        votes=prepare(nodes,FIRST)
        self.assertFalse(nodes[1].commit(FIRST,[votes[0],votes[0],votes[2]],FIRST,1))
        bad=replace(votes[1],request=replace(FIRST,links=(3,)))
        self.assertFalse(nodes[1].commit(FIRST,[votes[0],bad,votes[2]],FIRST,1))
        self.assertIsNone(nodes[2].prepare(replace(FIRST,number=2),replace(FIRST,number=2),2,closed=False))

    def test_expiry_and_replay(self):
        nodes=fresh()
        votes=prepare(nodes,FIRST)
        p=nodes[1]
        self.assertTrue(p.commit(FIRST,votes,FIRST,WINDOW-1))
        self.assertFalse(p.commit(FIRST,votes,FIRST,WINDOW-1))
        self.assertIsNone(p.allocate(WINDOW))
        self.assertIsNone(p.active)
        self.assertFalse(p.commit(FIRST,votes,FIRST,WINDOW+1))

    def test_renewal_does_not_reissue_during_vote(self):
        nodes=fresh()
        p=nodes[1]
        self.assertTrue(p.commit(FIRST,prepare(nodes,FIRST),FIRST,1))
        renew=replace(FIRST,number=2,renew=True)
        votes=prepare(nodes,renew,5)
        issued=p.allocate(6)
        self.assertTrue(p.commit(renew,votes,renew,7))
        self.assertNotIn(issued,p.free)
        self.assertIsNotNone(p.allocate(WINDOW))
        self.assertIsNone(p.allocate(WINDOW+5))

    def test_late_renewal_fails(self):
        nodes=fresh()
        p=nodes[1]
        p.commit(FIRST,prepare(nodes,FIRST),FIRST,1)
        renew=replace(FIRST,number=2,renew=True)
        votes=prepare(nodes,renew,6)
        self.assertFalse(p.commit(renew,votes,renew,WINDOW))
        self.assertIsNone(p.active)

    def test_pool(self):
        nodes=fresh()
        nodes[2].occupied={100,101}
        nodes[3].occupied={102}
        p=nodes[1]
        self.assertTrue(p.commit(FIRST,prepare(nodes,FIRST),FIRST,1))
        self.assertEqual({p.allocate(2) for _ in range(147)},POOL-{100,101,102})
        self.assertIsNone(p.allocate(2))
        for history in (None,POOL,{99},{False}):
            nodes=fresh()
            nodes[3].occupied=history
            self.assertFalse(nodes[1].commit(FIRST,prepare(nodes,FIRST),FIRST,1))

    def test_split_and_time(self):
        for bad in (dict(links=(2,2)),dict(center=True),dict(boots=((1,2),(1,1))),dict(number=0)):
            with self.assertRaises(ValueError):
                replace(FIRST,**bad)
        self.assertIsNone(replace(FIRST,links=(1,3)).role)
        self.assertIsNone(replace(FIRST,boots=((1,1),)).role)
        nodes=fresh()
        votes=prepare(nodes,FIRST)
        self.assertTrue(nodes[1].commit(FIRST,votes,FIRST,3))
        with self.assertRaises(ValueError):
            nodes[1].tick(2)
        self.assertIsNone(nodes[1].active)


class Audit(unittest.TestCase):
    def test_snapshot(self):
        raw=['1','0','false','2','L|10.77.33.110|true','L|10.77.33.2|false',
             '1','10.77.33.100-10.77.33.249','01:00:00','END']
        self.assertEqual(parse(1,raw),((2,False),(110,True)))
        for i,v in [(1,'1'),(2,'true'),(3,'1'),(4,'L|192.168.1.2|false'),(8,'02:00:00')]:
            copy=raw[:]
            copy[i]=v
            with self.assertRaises(ValueError):
                parse(1,copy)
        for n in IDS:
            self.assertNotRegex(query(n),r'\b(set|add|remove|disable|enable|reset|host-name|mac-address)\b')
