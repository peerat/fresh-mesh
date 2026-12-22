import unittest
import edge_router as er


class Router(unittest.TestCase):
    def test_control(self):
        for n in (1, 2):
            peer = 3 - n
            cfg = er.control(n)
            self.assertTrue(all("ether" not in line and "dhcp" not in line for line in cfg))
            self.assertEqual(sum("address-list-timeout=4s" in x for x in cfg), len(er.SIGNALS[peer]))
            self.assertEqual(sum("chain=field-fwd action=drop" in x for x in cfg), 2)
            self.assertTrue(any("in-interface=!fresh-ctl" in x for x in cfg))
            key = "A"*43 + "="
            cmd, = er.connect_peer(n, key)
            self.assertNotIn("private-key", cmd)
            for i in er.SIGNALS[peer]:
                self.assertIn(f"{er.NET}.{i}/32", cmd)
                self.assertIn(f"src-address={er.NET}.{i} ", er.pulse(peer,i))
                with self.assertRaises(ValueError):
                    er.pulse(n, i)
        with self.assertRaises(ValueError):
            er.connect_peer(1, '"; /system reboot')
        with self.assertRaises(ValueError):
            er.control(3)

    def test_bounded(self):
        for n in (1, 2):
            prep, body, restore = er.trial(n)
            self.assertIn("disabled=yes", prep[-1])
            self.assertIn("interface=ether5", prep[-1])
            self.assertIn("disabled=yes", restore[0])
            self.assertIn("nat enable", restore[1])
            self.assertIn("fmEnd ($fmNow + 25s)", body)
            self.assertIn("on-error=", body)
            self.assertIn("packets]", body)
            self.assertNotIn("address-list find", body)
            self.assertIn("$fmClose", body)
            self.assertNotRegex(body, r"ether[1-4]|/system scheduler|poe-out")
            for suffix in er.SIGNALS[n]:
                self.assertIn(er.pulse(n, suffix), body)
            self.assertNotIn("private-key", body)
        for invalid in (0, 46, True, "25"):
            with self.assertRaises(ValueError):
                er.bounded(2, invalid)

    def test_interlocks(self):
        first = er.primary()
        self.assertIn("$fmDown && (!$fmUp)", first)
        self.assertIn("$fmUp && (!$fmDown) && (!$fmLink)", first)
        self.assertIn(er.SAFE, first)
        self.assertIn(er.ISOLATED, first)
        self.assertIn('>= 10s', first)
        second = er.secondary()
        self.assertNotIn("dhcp-server enable", second)
        self.assertIn("$fmReady && $fmGrant", second)
        self.assertLess(second.index(er.ISOLATED), second.index(er.pulse(2,4)))
        for line in er.remove_control():
            self.assertIn("comment=FM-control", line)

    def test_handoff_window(self):
        for n in (1, 2):
            prep, script, restore = er.trial(n, handoff=True)
            self.assertEqual((prep, restore), er.trial(n)[::2])
            self.assertIn('fmEnd ($fmNow + 360s)', script)
            self.assertIn('($fmNow + 150s) < $fmEnd', script)
            self.assertIn('($fmNow + 32s) < $fmEnd', script)
            self.assertEqual(script.count(':set fmEnd '), 2)
            self.assertIn('$fmSeen && ' + ('($fmDown && (!$fmUp))' if n == 1 else '(!$fmLink)'), script)
            self.assertNotIn('fmSeen', er.bounded(n))
        with self.assertRaises(ValueError):
            er.bounded(1, 45, handoff=True)

    def test_return_with_stale_slave(self):
        good = [str(v[2]) for v in er.RETURN_CHECKS.values()]
        self.assertEqual(er.return_issues(good), {})
        bad = good.copy()
        for key, actual in (("slave", "1"), ("invalid_filter", "5"), ("invalid_nat", "1"), ("masquerade", "0")):
            bad[list(er.RETURN_CHECKS).index(key)] = actual
        self.assertEqual(er.return_issues(bad), dict(slave=1, invalid_filter=5, invalid_nat=1, masquerade=0))
        with self.assertRaises(ValueError):
            er.return_issues(good[:-1])
