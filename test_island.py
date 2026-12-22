import itertools
import unittest
from ipaddress import ip_address
from island import RANGES, WAIT, plan, step, watch, checker


class Island(unittest.TestCase):
    def test_isolation(self):
        isolated = dict(link1=False, link2=False, wds=False)
        count = 0
        for i in range(WAIT + 2):
            count, active = step(count, **isolated)
            self.assertEqual(active, i >= WAIT - 1)
        for signals in itertools.product([True, False], repeat=4):
            a, b, radio, ready = signals
            if a or b or radio or not ready:
                self.assertEqual(step(count, link1=a, link2=b, wds=radio, ready=ready), (0, False))
        self.assertEqual(step(0, **isolated), (1, False))

    def test_disjoint(self):
        ips = set()
        for part in RANGES.split(","):
            a, b = (int(ip_address(x)) for x in part.split("-"))
            ips.update(str(ip_address(x)) for x in range(a, b + 1))
        self.assertEqual(ips, {f"10.77.33.{x}" for x in [*range(3, 11), *range(250, 255)]})

    def test_plan(self):
        commands = plan("02:00:00:00:00:01")
        self.assertEqual(commands, plan("02:00:00:00:00:01"))
        self.assertIn("disabled=yes", commands[2])
        self.assertIn("authoritative=no", commands[2])
        self.assertIn("gateway=10.77.33.12 ", commands[1])
        self.assertFalse(any("ip address add" in c or "ether4" in c for c in commands))
        self.assertTrue(all("in-interface=field-l2" in c for c in commands if "firewall" in c))
        self.assertIn(watch(), commands[-2])
        self.assertIn("on-error={ :set alone false }", checker())
        for invalid in ["01:00:00:00:00:01", "00:00:00:00:00:00", "xx; bogus"]:
            with self.assertRaises(ValueError):
                plan(invalid)
