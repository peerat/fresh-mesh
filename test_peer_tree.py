from itertools import combinations
import unittest

from peer_tree import converge


class PeerTree(unittest.TestCase):
    def test_single(self):
        self.assertEqual(converge({89: 12}, []),
                         dict(roots={89: 89}, parents={89: None}, costs={89: 0},
                              rounds=1, forwarding=[], alternate=[]))

    def test_equal_paths(self):
        nodes = {1: 300, 8: 400, 19: 100, 51: 200}
        edges = [(1, 19, 3), (51, 19, 4), (8, 1, 2), (51, 8, 1), (19, 8, 20)]
        result = converge(nodes, edges)
        self.assertEqual(result["roots"], dict.fromkeys(nodes, 19))
        self.assertEqual(result["costs"], {1: 3, 8: 5, 19: 0, 51: 4})
        self.assertEqual(result["parents"], {1: 19, 8: 51, 19: None, 51: 19})
        self.assertEqual(result["alternate"], [(1, 8), (8, 19)])
        self.assertEqual(result, converge(nodes, [(b, a, c) for a, b, c in reversed(edges)]))

    def test_split_merge(self):
        nodes = {23: 9, 62: 3, 10: 8, 12: 17, 88: 1}
        split = [(23, 62, 1), (10, 12, 1)]
        joined = split + [(23, 10, 10), (88, 12, 1)]
        before = converge(nodes, joined)
        self.assertEqual(before["roots"], dict.fromkeys(nodes, 88))
        after = converge(nodes, split)
        self.assertEqual(after["roots"], {23: 62, 62: 62, 10: 10, 12: 10, 88: 88})
        self.assertEqual(after["parents"], {23: 62, 62: None, 10: None, 12: 10, 88: None})
        self.assertEqual(before, converge(nodes, split + joined[2:]))

    def test_limits(self):
        nodes = {n: 100 - n for n in range(1, 90)}
        chain = converge(nodes, [(n, n + 1, 2) for n in range(1, 89)])
        self.assertEqual(chain["rounds"], 89)
        self.assertEqual(chain["costs"][1], 176)
        full = converge(nodes, [(a, b, 1) for a, b in combinations(nodes, 2)])
        self.assertEqual(full["forwarding"], [(n, 89) for n in range(1, 89)])
        self.assertEqual(len(full["alternate"]), 89 * 88 // 2 - 88)

    def test_all_five_node_graphs(self):
        # Независимая сверка с алгоритмом Флойда — Уоршелла для 1024 графов.
        nodes = {1: 7, 4: 6, 7: 2, 13: 5, 89: 1}
        pairs = list(combinations(nodes, 2))
        for mask in range(1 << len(pairs)):
            edges = [(i, j, (i + j) % 5 + 1)
                     for bit, (i, j) in enumerate(pairs) if mask & (1 << bit)]
            tree = converge(nodes, edges)
            dist = {(i, j): 0 if i == j else float("inf") for i in nodes for j in nodes}
            for i, j, w in edges:
                dist[i, j] = dist[j, i] = w
            for k in nodes:
                for i in nodes:
                    for j in nodes:
                        dist[i, j] = min(dist[i, j], dist[i, k] + dist[k, j])
            links = {(i, j) for i, j, _ in edges}
            used = set()
            for n in nodes:
                root = min((i for i in nodes if dist[n, i] < float("inf")), key=nodes.get)
                self.assertEqual(tree["roots"][n], root)
                self.assertEqual(tree["costs"][n], dist[n, root])
                seen = set()
                while n != root:
                    self.assertNotIn(n, seen)
                    seen.add(n)
                    p = tree["parents"][n]
                    self.assertIn(p, nodes)
                    edge = tuple(sorted((n, p)))
                    self.assertIn(edge, links)
                    used.add(edge)
                    n = p
                self.assertIsNone(tree["parents"][root])
            self.assertEqual(tree["forwarding"], sorted(used))
            self.assertEqual(tree["alternate"], sorted(links - used))

    def test_invalid(self):
        for nodes in ({}, {0: 8}, {90: 2}, {True: 3}, {1: True}, {1: 2, 3: 2}):
            self.assertRaises(ValueError, converge, nodes, [])
        for edges in (None, [(1, 2)], [(1, 1, 1)], [(2, 3, 1)], [(1, 2, False)],
                      [(1, 2, 0)], [(True, 2, 5)], [(1, 2, 1), (2, 1, 2)]):
            self.assertRaises(ValueError, converge, {1: 4, 2: 5}, edges)
