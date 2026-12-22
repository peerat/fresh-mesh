import unittest
import edge_lab as lab


def state(link=0):
    s = dict.fromkeys([*lab.CHECKS, *lab.MORE], 0)
    s.update(wan_link=link, lan3=1, lan4=1, ap=1, transit=1, wds=1)
    return s


class Lab(unittest.TestCase):
    def test_external(self):
        for owner in (1, 2):
            pair = {n: state(int(n == owner)) for n in (1, 2)}
            pair[2]["dynamic"] = 1
            self.assertEqual(lab.decide(pair), "wait_isolated")
            self.assertEqual(lab.decide(pair, ready=True), f"external_{owner:02}")
            for n in (1, 2):
                for key in set(lab.CHECKS) - {"wan_link"}:
                    pair[n][key] = 1
                    self.assertEqual(lab.decide(pair, ready=True), "stop_local_services")
                    pair[n][key] = 0
            pair[owner].update(mesh5=1, active5=1)
            pair[3-owner]["dhcp"] = 1
            self.assertEqual(lab.decide(pair, ready=True), "stop_and_isolate")

    def test_fail_closed(self):
        for bad in (dict(transit=0), dict(lan4=0), dict(bridge5=1), dict(mesh5=1),
                    dict(wan_link=1), dict(dhcp=-1), dict(unknown=0)):
            self.assertEqual(lab.decide({1: state(1), 2: state() | dict(dynamic=1) | bad}, ready=True),
                             "stop_and_isolate")
        self.assertEqual(lab.decide({1: state(1)}, ready=True), "stop_and_isolate")
        with self.assertRaises(ValueError):
            lab.decode(["0"] * 3)

    def test_no_lan_mutations(self):
        for n in (1, 2):
            self.assertEqual(lab.gate(n, 3-n), [])
            self.assertEqual(len(lab.gate(n, n)), 2)
            for cmd in lab.prepare(n) + lab.gate(n, n):
                self.assertFalse(any(p in cmd for p in ("ether3", "ether4", "poe-out")))
            self.assertTrue(all("interface=ether5" in c for c in lab.gate(n, n)))

    def test_report(self):
        def lines(s):
            return [str(bool(v)).lower() if k == "dns" else str(v) for k, v in s.items()]
        snapshot = lab.report({1: lines(state(1)), 2: lines(state() | dict(dynamic=1))})
        self.assertFalse(snapshot["apply"])
        self.assertEqual(snapshot["action"], "wait_isolated")
        with self.assertRaises(ValueError):
            lab.report({2: lines(state() | dict(dynamic=1))})

    def test_radio_only(self):
        pair = {1: state(1) | dict(transit=0, radio_port=1),
                2: state() | dict(transit=0, dynamic=1)}
        self.assertEqual(lab.decide(pair, ready=True), 'external_01')
        for node, key in ((1, 'radio_port'), (2, 'dynamic'), (2, 'wds')):
            bad = {**pair, node: pair[node] | {key: 0}}
            self.assertEqual(lab.decide(bad, ready=True), "stop_and_isolate")
