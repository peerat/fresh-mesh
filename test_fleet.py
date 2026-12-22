import json
import tempfile
import unittest
from pathlib import Path

import field
import fleet
import planner
import templates


ROWS = json.loads(field.REG.read_text())
RAW = (field.BASE / "examples/node1.txt").read_text()
ROW = ROWS[0]


class Fleet(unittest.TestCase):
    def test_all_models(self):
        for row in ROWS[:3]:
            s = fleet.parse(RAW)
            aliases, arch, count, _ = fleet.PROFILES[row["model"]]
            s["routerboard"]["model"] = row["model"]
            s["resource"].update({"board-name": sorted(aliases)[0], "architecture-name": arch})
            if count == 2:
                s["interfaces"].append(dict(name="wlan2", type="wlan"))
            self.assertEqual(fleet.inspect(row, s, "ether3"), [])

    def test_incomplete(self):
        for old in ("===end===", "===ports===", "serial-number:", "===ipv6filters==="):
            with self.assertRaises((ValueError, KeyError)):
                fleet.parse(RAW.replace(old, ""))

    def test_profile_and_conflicts(self):
        for old, new in [
            ("951Ui-2HnD", "951G-2HnD"), ("81.4MiB", "200KiB"), ("72.0MiB", "2MiB"),
            ("version: 7", "version: 6"), ("1 name=wireless", "1 X name=wireless"),
            ("wireless", "wifi-qcom-ac"), ("poe-out=off", "poe-out=auto-on"),
            ("name=ether4 type", "name=uplink type"), ("2 R name", "2 name"),
            ("===ports===", "===ports===\n0 interface=ether4 bridge=old"),
            ("===addresses===", "===addresses===\n0 address=192.168.88.1/24 interface=ether4"),
            ("===addresses===", "===addresses===\n0 address=10.77.33.250/16 interface=ether4"),
            ("===pools===", "===pools===\n0 ranges=10.77.32.250-10.77.34.10"),
            ("===leases===", "===leases===\n0 address=10.77.33.100"),
            ("===filters===", "===filters===\n0 chain=input action=accept"),
        ]:
            with self.subTest(old=old):
                self.assertTrue(fleet.inspect(ROW, fleet.parse(RAW.replace(old, new)), "ether3"))

    def test_board_swap_same_address(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            serial = fleet.parse(RAW)["serial"]
            self.assertFalse(fleet.registry(base, ROWS, serial, 1))
            for _ in range(2):
                self.assertTrue(fleet.registry(base, ROWS, serial, 1, True))
            swapped = fleet.parse(RAW.replace(serial, "DEMO0002"))
            for other, node in [(swapped["serial"], 1), (serial, 2)]:
                with self.assertRaises(ValueError):
                    fleet.registry(base, ROWS, other, node, True)

    def test_compare(self):
        for r in ROWS[:3]:
            steps = templates.build(r, [i for i in (1, 2, 3) if i != r["id"]])
            export = "\n".join(cmd for _, cmd, _ in steps)
            self.assertEqual(planner.compare(steps, export), ["same"] * len(steps))
            self.assertEqual(export.count("_MAC>"), 4)
            self.assertIn("review", planner.compare(steps, export + "\n/interface wireless set wlan1 disabled=yes"))
            self.assertIn("conflict", planner.compare(steps, export + "\n" + steps[0][1]))
            self.assertIn("conflict", planner.compare(steps, "/interface mesh\nadd name=field-l2"))

    def test_inert(self):
        export = b'# /system reboot\n/interface mesh\nadd name=x comment=":execute bad"'
        args = (ROWS, ROW, RAW.encode(), export, "ether3", [], False)
        key, files = planner.bundle(*args)
        self.assertEqual((key, files), planner.bundle(*args))
        for i, value in [(2, b"other"), (3, None), (4, "ether4"), (6, True)]:
            self.assertNotEqual(key, planner.bundle(*args[:i], value, *args[i+1:])[0])
        for name, data in files.items():
            self.assertNotIn("DEMO0001", data)
            self.assertNotIn("execute bad", data)
            if name.endswith(".rsc"):
                self.assertTrue(all(l.startswith(("#", ":error ")) for l in data.splitlines()))
        with tempfile.TemporaryDirectory() as tmp:
            dest = planner.save(tmp, key, files)
            self.assertEqual(dest, planner.save(tmp, key, files))
            (dest / "plan.rsc").write_text("changed")
            with self.assertRaises(ValueError):
                planner.save(tmp, key, files)

    def test_crosscheck(self):
        data = RAW.replace("===pools===", "===pools===\n0 ranges=192.168.88.10-192.168.88.25")
        result = fleet.crosscheck(ROWS, {n: (fleet.parse(data), "ether3") for n in (1, 2)})
        for issue in ("повтор платы", "повтор IP", "нет снимка", "пересечение пулов"):
            self.assertIn(issue, str(result))

    def test_candidate_no_commands(self):
        candidate = field.propose(ROWS, "hAP ax2")
        _, files = planner.bundle(ROWS + [candidate], candidate, b"testing", None, "ether3", [], False)
        self.assertNotIn(" add ", files["plan.rsc"])
        self.assertFalse(json.loads(files["manifest.json"])["apply"])

    def test_firewall_order(self):
        steps = templates.build(ROW)
        export = "\n".join(cmd for _, cmd, _ in reversed(steps) if "firewall filter" in cmd)
        self.assertIn("review", planner.compare(steps, export))

    def test_terse_firewall_comment(self):
        line = "16   comment=defconf: rfc4890 drop hop-limit=1 chain=forward action=drop protocol=icmpv6 hop-limit=equal:1"
        raw = RAW.replace("===ipv6filters===", "===ipv6filters===\n" + line)
        rule = fleet.parse(raw)["ipv6filters"][0]
        self.assertEqual(rule["hop-limit"], "equal:1")
        self.assertEqual(rule["comment"], "defconf: rfc4890 drop hop-limit=1")
        for extra in (" hop-limit=equal:2", " chain=input"):
            with self.assertRaises(ValueError):
                fleet.parse(raw.replace(line, line + extra))

    def test_disabled_dhcp_is_not_an_active_server(self):
        for rows, active in [("0 X name=defconf", False), ("0 name=defconf disabled=yes", False),
                             ("0 I name=defconf", True), ("0 X name=defconf\n1 name=other", True)]:
            snapshot = fleet.parse(RAW.replace("===servers===", "===servers===\n" + rows))
            errors = fleet.inspect(ROW, snapshot, "ether3")
            self.assertEqual(any("второй сервер" in err for err in errors), active)
