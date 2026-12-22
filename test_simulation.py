import json
import unittest

from simulation import Health, Pools, election, priority, run


class Failover(unittest.TestCase):
    def setUp(self):
        self.report = run()

    def test_partitions(self):
        stages = self.report["stages"]
        self.assertEqual([[p["dhcp"] for p in s["parts"]] for s in stages],
                         [[1], [2, 3], [1, 2, 3], [3]])
        self.assertFalse(any(s["conflicts"] for s in stages))
        self.assertEqual([p["lease"] for p in stages[2]["parts"]], [101, 151, 201])
        self.assertFalse(any(p["internet"] for p in stages[2]["parts"]))
        self.assertEqual(json.loads(json.dumps(self.report)), run())

    def test_priorities(self):
        values = {priority(i, up) for up in (False, True) for i in range(1, 90)}
        self.assertEqual(len(values), 178)
        self.assertTrue(0 < min(values) < max(values) < 255)
        self.assertEqual(election([1, 89], {89})["masters"], [89])
        self.assertRaises(ValueError, priority, 90, True)

    def test_hysteresis(self):
        self.assertEqual([r["master"] for r in self.report["wan_trace"]],
                         [1, 1, 1, 1, 2, 2, 1, 1, 1, 3])
        health = Health(True)
        for probe in [False, True, False]:
            health.sample(probe)
            self.assertTrue(health.online)

    def test_split_brain(self):
        loss = self.report["multicast_loss"]
        self.assertTrue(loss["split_brain"])
        self.assertEqual(loss["masters"], [1, 2, 3])

    def test_renewal(self):
        self.assertEqual(self.report["renewal"], dict(
            owner="ACK", new_master_broadcast="IGNORE", new_master_authoritative="NAK",
            new_master_unicast="NAK", after_expiry=203))

    def test_fourth(self):
        new = self.report["fourth"]
        self.assertTrue(new["overlap_rejected"] and new["previous_leases_unchanged"])
        self.assertIsNone(new["isolated_lease"])
        self.assertFalse(new["dhcp_ready"])
        self.assertEqual(new["new_kit_lease"], 211)
        self.assertTrue(new["new_kit_preserved"])

    def test_pool_integrity(self):
        pool = Pools()
        pool.reserve(1, 100, 149)
        self.assertEqual(pool.allocate(1, "a", {100}), 101)
        pool.reserve(1, 100, 149)
        self.assertEqual(pool.allocate(1, "a"), 101)
        for args in [(1, 100, 140), (2, 149, 199), (2, 200, 250), (3, 99, 100)]:
            self.assertRaises(ValueError, pool.reserve, *args)
        self.assertEqual(self.report["exhaustion"], dict(granted=50, last=None))
        self.assertEqual(self.report["conflict_after_merge"], [100])
        self.assertEqual(self.report["shared_pool_counterexample"], [100])
