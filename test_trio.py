import unittest
from dataclasses import replace
from itertools import combinations

from trio import Controller, Decision, NODES, POOLS, View, target


def snapshot(group=NODES, links=(), opened=(), servers=()):
    return {n: View(frozenset(group if n in group else [n]), n in links,
                    n in opened, n in servers, True) for n in NODES}


class Trio(unittest.TestCase):
    def test_all_partitions_and_link_sets(self):
        for group in [(), *combinations(sorted(NODES), 2), NODES]:
            for count in range(4):
                for links in combinations(NODES, count):
                    decision = target(snapshot(group, links))
                    live = set(group).intersection(links)
                    if not group or len(live) > 1:
                        self.assertEqual((decision.eth5, decision.dhcp), (None, None))
                    elif live:
                        self.assertEqual(decision, Decision("external", eth5=min(live)))
                    else:
                        self.assertEqual(decision, Decision("local", dhcp=min(group)))

    def test_pools(self):
        self.assertTrue(set(POOLS[1]).isdisjoint(POOLS[2]))
        self.assertEqual(set(POOLS[1]) | set(POOLS[2]), set(range(100, 250)))

    def test_split_rejoin(self):
        c = Controller()
        for t in range(10):
            self.assertEqual(c.observe(snapshot(), t), Decision("wait"))
        self.assertEqual(c.observe(snapshot(), 10), Decision("local", dhcp=1))
        self.assertEqual(c.observe(snapshot(servers=[1]), 11), Decision("local", dhcp=1))
        self.assertEqual(c.observe(snapshot([2, 3], servers=[1]), 12), Decision("close_first"))
        for t in range(13, 23):
            self.assertEqual(c.observe(snapshot([2, 3]), t), Decision("wait"))
        self.assertEqual(c.observe(snapshot([2, 3]), 23), Decision("local", dhcp=2))
        self.assertEqual(c.observe(snapshot(servers=[2]), 24), Decision("close_first"))
        self.assertEqual(c.observe(snapshot(), 25), Decision("wait"))

    def test_failure(self):
        c = Controller()
        live = snapshot(links=[3])
        self.assertEqual(c.observe(live, 0), Decision("wait"))
        self.assertEqual(c.observe(live, 2), Decision("external", eth5=3))
        self.assertEqual(c.observe(snapshot(links=[3], opened=[3]), 3),
                         Decision("external", eth5=3))
        self.assertEqual(c.observe(snapshot(links=[1, 3], opened=[3]), 4),
                         Decision("multiple_links"))
        self.assertEqual(c.observe(snapshot(links=[1], opened=[3]), 5), Decision("close_first"))
        self.assertEqual(c.observe(live, 6), Decision("wait"))
        self.assertEqual(c.observe(live, 10), Decision("clock"))
        self.assertEqual(c.observe(live, 11), Decision("wait"))
        self.assertEqual(c.observe(live, 11), Decision("clock"))

    def test_uncertainty(self):
        frame = snapshot()
        self.assertEqual(target({1: frame[1], 2: frame[2]}), Decision("incomplete"))
        for value in (replace(frame[3], verified=False), replace(frame[3], link=1), None):
            self.assertEqual(target(frame | {3: value}), Decision("unverified"))
        self.assertEqual(target(frame | {3: snapshot([1, 2])[3]}), Decision("inconsistent"))
        for current in (snapshot(servers=[1]), snapshot([1, 2], opened=[3]),
                        snapshot(opened=[1], servers=[2])):
            self.assertEqual(Controller().observe(current, 0), Decision("close_first"))
