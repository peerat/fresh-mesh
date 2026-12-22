import itertools
import unittest

from edge_mode import next_action


class EdgeMode(unittest.TestCase):
    def test_interlocks(self):
        for flags in itertools.product((False, True), repeat=9):
            links, isolated, off = flags[:2], flags[2:4], flags[4:6]
            ready, stable, verified = flags[6:]
            result = next_action(links=links, isolated=isolated, local_off=off,
                                 ready=ready, stable_empty=stable, verified=verified)
            if result.startswith("external_"):
                self.assertTrue(verified and ready and all(off))
                self.assertEqual(sum(links), 1)
                self.assertTrue(isolated[links.index(False)])
                self.assertEqual(int(result[-2:]), 1 + links.index(True))
            if result == "local_primary_only":
                self.assertTrue(verified and stable and all(isolated) and not any(links))
            if not verified or all(links):
                self.assertEqual(result, "stop_and_isolate")

    def test_sequence(self):
        def step(links, isolated=(True, True), off=(True, True), ready=True):
            return next_action(links=links, isolated=isolated, local_off=off,
                               ready=ready, stable_empty=True, verified=True)
        self.assertEqual(step((False, False)), "local_primary_only")
        self.assertEqual(step((True, False), off=(False, True)), "stop_local_services")
        self.assertEqual(step((True, False), ready=False), "wait_isolated")
        self.assertEqual(step((True, False)), "external_01")
        self.assertEqual(step((False, False), (False, True)), "isolate_uplinks")
        self.assertEqual(step((False, True)), "external_02")
        self.assertEqual(step((False, None)), "stop_and_isolate")

    def test_static_clients_keep_l2(self):
        from edge_mode import quiet
        from transparent import plan
        from island import checker
        rows = [dict(id=n, role="mesh") for n in (1, 2)]
        for n in (1, 2):
            # При отключении локальных служб не менять порты и фильтры.
            for command in quiet(n):
                self.assertTrue(command.startswith(("/ip dhcp-server disable ",
                    "/ip address disable ", "/ip dns set ", "/system scheduler disable ", ":if ")))
                self.assertNotIn("ether3", command)
                self.assertNotIn("ether4", command)
            for node in plan(rows, n)["nodes"].values():
                self.assertIn("ether3", node["clients"])
                self.assertIn("ether4", node["clients"])
            self.assertNotIn("ether3", checker())
            self.assertNotIn("ether4", checker())
