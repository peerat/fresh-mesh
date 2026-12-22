import itertools
import unittest
from dataclasses import replace

from pair_transport import action, State, schedule


class Pair(unittest.TestCase):
    def test_never_enable_over_live_path(self):
        for values in itertools.product((False, True), repeat=6):
            s = State(*values)
            change = action(s)
            if change in ("1 on", "2 on"):
                self.assertTrue(s.off1 and s.off2 and not s.radio and not s.joined)
            if change == "radio on":
                self.assertTrue(s.off1 and s.off2 and not s.link1 and not s.link2)

    def test_convergence(self):
        for values in itertools.product((False, True), repeat=6):
            s = State(*values)
            for _ in range(8):
                cmd = action(s)
                if cmd:
                    target, value = cmd.split()
                    if target == "radio":
                        s = replace(s, radio=value == "on")
                    else:
                        s = replace(s, **{"off" + target: value == "off"})
                s = replace(s, joined=s.radio)
            self.assertIsNone(action(s))
            self.assertEqual(int(not s.off1) + int(not s.off2) + int(s.joined), 1)
            self.assertEqual(s.radio, not (s.link1 or s.link2))

    def test_scheduler_limits(self):
        cmd = schedule()
        self.assertIn("policy=read,write disabled=yes", cmd)
        for forbidden in ("ether5", "ether3", "ether4", "poe-out", "/interface ethernet set", "password"):
            self.assertNotIn(forbidden, cmd)

    def test_standby(self):
        from pair_transport import body
        code = body(standby=True)
        self.assertNotIn("/interface wireless set", code)
        self.assertIn("enable $fmWds", code)
        self.assertIn("disable $fmWds", code)
        for start, target in ((State(False, False, True, False, False, False),
                               ["2 off", "radio on"]),
                              (State(False, True, True, True, True, False),
                               ["radio off", "2 on"])):
            self.assertEqual(action(start), target[0])
            self.assertEqual(action(replace(start, off2=True, radio=False)), target[1])

    def test_rapid(self):
        from pair_transport import rapid_body, COMMANDS
        code = rapid_body()
        self.assertIn("$fmAge >= 15s", code)
        self.assertIn("$fmAge >= 1m", code)
        self.assertIn("from=1 to=2", code)
        self.assertLess(code.index("from=1"), code.index(":local joined"))
        for key, cmd in COMMANDS.items():
            self.assertEqual(cmd + "; :set fmAgain true" in code, key.endswith(" off"))
        self.assertNotIn("fresh-wds02", code)
        self.assertNotIn("/interface ethernet set", code)

    def test_reset_peer(self):
        from pair_transport import rapid_body
        code = rapid_body(reset_peer=True)
        self.assertIn("disable $fmWds; /interface wireless wds disable fresh-wds02 }", code)
        self.assertIn("(!$radio)", code)
        self.assertNotIn("/interface wireless set wlan1", code)

    def test_static_binding_before_changes(self):
        from pair_transport import rapid_body
        code = rapid_body(reset_peer=True)
        self.assertIn('mesh=field-l2 and comment="FIELD-01-standby"', code)
        self.assertNotIn("interface=fresh-wds02 and", code)
        self.assertLess(code.index("fresh standby count"), code.index("fresh standby binding"))
        self.assertLess(code.index("fresh standby binding"), code.index("wds enable"))
        self.assertIn('get $fmWds interface] != "fresh-wds02"', code)
