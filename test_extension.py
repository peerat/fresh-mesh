import unittest

import extension
import radio_reserve


def sample(*ids):
    return {n: f"02:00:00:00:AA:{n:02X}" for n in ids}


class Extension(unittest.TestCase):
    def test_leaf(self):
        plan = extension.render(4, 1, None, sample(4, 1), {2})
        self.assertEqual(list(plan), [1, 4])
        for n, p in [(4, 1), (1, 4)]:
            lines = plan[n]
            self.assertEqual(len(lines), 4)
            self.assertIn(f"name=fresh-wds{p:02}", lines[2])
            self.assertIn(f"comment=FIELD-{n:02}-star-{p:02}", lines[3])
            self.assertNotIn("scheduler", " ".join(lines))

    def test_dynamic_parent(self):
        addresses = sample(1, 2, 4)
        plan = extension.render(4, 1, 2, addresses, {2})
        self.assertEqual(plan, extension.render(4, 1, 2, addresses, {2}))
        self.assertEqual(list(plan), [1, 2, 4])
        for parent in (1, 2):
            self.assertIn("access-list add", plan[parent][0])
            self.assertIn("connect-list add", plan[parent][1])
            for line in plan[parent][:2]:
                self.assertIn(f"mac-address={addresses[4]}", line)
            self.assertNotIn("scheduler", " ".join(plan[parent]))
        self.assertEqual(len(plan[2]), 2)
        self.assertEqual(len(plan[1]), 4)
        self.assertEqual(len(plan[4]), 10)
        self.assertIn("disabled=no", plan[4][2])
        self.assertIn("disabled=yes", plan[4][6])
        self.assertIn("disabled=no", plan[4][7])
        self.assertIn("FIELD-04-triangle-02", plan[4][7])
        self.assertEqual(extension._reserve(3, 1, 2), radio_reserve.install())

    def test_order_and_scope(self):
        for a, b in [(2, 1), (4, 3), (88, 12)]:
            plan = extension.render(89, a, b, sample(a, b, 89), set())
            script, enable = plan[89][-2:]
            self.assertIn(f"fresh-wds{a:02} running", script)
            self.assertIn(f"wds disable fresh-wds{b:02}", script)
            self.assertIn(f"wds enable fresh-wds{b:02}", script)
            self.assertIn(f"FIELD-89-star-{a:02}", script)
            self.assertIn(f"FIELD-89-triangle-{b:02}", script)
            self.assertEqual(enable, "/system scheduler enable fresh-radio89")
            self.assertIn("disabled=no", plan[b][2])
            self.assertNotRegex(script, "FIELD-03-|fresh-radio03|dhcp|ether[1-5]|password")
            self.assertNotIn("wds-mode=", " ".join(plan[a]))

    def test_invalid(self):
        addresses = sample(1, 2, 3, 4, 5)
        for n, a, b in [(3, 1, 2), (90, 1, 2), (4, 4, 2), (4, 1, 5),
                        (4, 1, 1), (4, True, 2), (4, 1, False), (4, 0, 2)]:
            with self.assertRaises(ValueError):
                extension.render(n, a, b, addresses, set())
        for bad in [addresses[2].lower(), "00:00:00:00:00:00", "FF:FF:FF:FF:FF:FF",
                    "01:02:03:04:05:06", addresses[1] + ";", None]:
            with self.assertRaises(ValueError):
                extension.render(4, 1, 2, {**addresses, 1: bad}, {2})
        with self.assertRaises(ValueError):
            extension.render(4, 1, 2, sample(1, 4), {2})
        for bad in [{4}, {True}, [2]]:
            with self.assertRaises(ValueError):
                extension.render(4, 1, 2, addresses, bad)
