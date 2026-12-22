import unittest
import transparent as t


class Transparent(unittest.TestCase):
    rows = [{"id": i, "role": "mesh"} for i in (1, 2, 3)]

    def test_one_link(self):
        for uplink in (1, 2):
            result = t.plan(self.rows, uplink)
            self.assertFalse(result["apply"])
            self.assertEqual(len(result["nodes"]), 2)
            for key, node in result["nodes"].items():
                self.assertEqual(node["ether5"], "field-l2" if key == f"FIELD-{uplink:02}" else "disabled")
                self.assertEqual(node["clients"], ["ether3", "ether4", "fresh mesh"])
                for service in ("dhcp", "dhcp6", "relay", "ra", "fallback", "masquerade", "wan_client"):
                    self.assertFalse(node[service])
        with self.assertRaises(ValueError):
            t.plan(self.rows, 3)

    def test_dormant_fallback(self):
        blank = {key: 0 for key in t.CHECKS}
        r = t.plan(self.rows, 1, "10.77.0.0/16", {1: blank, 2: dict(blank, watch=1)})
        self.assertIn("FIELD-02 watch = 1", r["blockers"])
        self.assertTrue(any("Пересечение" in x for x in r["blockers"]))
        self.assertFalse(t.plan(self.rows, 1, "192.168.1.0/24", {1: blank, 2: blank})["apply"])

    def test_read_only(self):
        self.assertTrue(all("print count-only" in c or c.startswith(":put") for c in t.query().split("; ")))
        for lines in ([], ["failure"] * len(t.CHECKS)):
            with self.assertRaises(ValueError):
                t.parse(lines)
