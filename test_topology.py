import json
import unittest
from itertools import product

from topology import plan


def mesh(n):
    return [{"id": i, "role": "mesh"} for i in range(1, n + 1)]


class Topology(unittest.TestCase):
    def test_defaults(self):
        rows = mesh(5)[::-1]
        result = plan(rows)
        self.assertEqual(result["parents"], {1: None, 2: 1, 3: 1, 4: 1, 5: 1})
        self.assertEqual(result["components"], [[1, 2, 3, 4, 5]])
        self.assertEqual(result["dhcp_candidate"], 1)
        json.dumps(result)
        self.assertEqual(rows, mesh(5)[::-1])

    def test_split(self):
        rows = mesh(4)
        self.assertEqual(plan(rows, [(1, 3)])["parents"][3], 2)
        self.assertEqual(plan(rows, [[3, 1], (3, 2)])["components"], [[1, 2, 4], [3]])
        self.assertEqual(plan(rows, [1])["components"], [[2, 3], [4]])
        self.assertEqual(plan(rows, [1, 2, 3, 4])["components"], [])
        for failures in ([1], [2], [(1, 2)], [2, 3, 4]):
            self.assertIsNone(plan(rows, failures)["dhcp_candidate"])

    def test_chain(self):
        rows = mesh(5)
        rows[3].update(primary=3, backup=2)
        rows[4].update(primary=4)
        self.assertEqual(plan(rows, [3])["parents"], {1: None, 2: 1, 4: 2, 5: 4})
        self.assertEqual(plan(rows, [1, 2])["components"], [[3, 4, 5]])
        self.assertEqual(plan(rows, [4])["components"], [[1, 2, 3], [5]])

    def test_all_failures(self):
        rows = mesh(4)
        rows[3].update(primary=3, backup=2)
        items = [1, 2, 3, 4, (2, 1), (3, 1), (3, 2), (4, 3), (4, 2)]
        for mask in product([False, True], repeat=len(items)):
            down = {i for i, bad in zip(items, mask) if bad}
            result = plan(rows, down)
            parents = result["parents"]
            self.assertEqual(set(parents), {1, 2, 3, 4} - down)
            for group in result["components"]:
                self.assertIsNone(parents[group[0]])
                for node in group[1:]:
                    self.assertIn(parents[node], group)
                    self.assertLess(parents[node], node)
                    self.assertNotIn((node, parents[node]), down)
                if len(group) == 1:
                    self.assertNotEqual(result["dhcp_candidate"], group[0])

    def test_invalid(self):
        for bad in ([], mesh(1), mesh(2) * 2, None, [{}]):
            self.assertRaises(ValueError, plan, bad)
        for field in (dict(id=90), dict(id=True), dict(role="candidate"),
                      dict(primary=3), dict(primary=None), dict(backup=4),
                      dict(backup=True), dict(backup=1)):
            self.assertRaises(ValueError, plan, mesh(2) + [mesh(3)[2] | field])
        for bad in ([True], [4], [(1, 1)], [(2, False)], [(1,)], None, "3"):
            self.assertRaises(ValueError, plan, mesh(3), bad)
