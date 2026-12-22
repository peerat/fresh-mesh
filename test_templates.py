import json
import unittest
from pathlib import Path

from templates import build


class Templates(unittest.TestCase):
    rows = json.loads(Path(__file__).with_name("inventory.json").read_text())[:3]

    def test_order_tags_rollback(self):
        order = "lan wifi firewall wan transport gateway dhcp".split()
        for row in self.rows:
            plan = build(row)
            self.assertEqual(plan, build(row))
            stages = [order.index(stage) for stage, _, _ in plan]
            self.assertEqual(stages, sorted(stages))
            tags = set()
            for _, command, undo in plan:
                self.assertTrue(command.startswith("/"))
                self.assertNotIn("poe-out", command)
                if " add " in command:
                    tag = command.split(" comment=")[1]
                    self.assertNotIn(tag, tags)
                    tags.add(tag)
                    self.assertIn(f'[find where comment="{tag}"]', undo)
                else:
                    self.assertFalse(undo)

    def test_l2(self):
        for row in self.rows:
            lines = [s for _, s, _ in build(row)]
            ports = [s.split("interface=")[1].split()[0] for s in lines
                     if s.startswith("/interface mesh port add")]
            dual = row["model"].startswith("RBD52")
            self.assertCountEqual(ports, ["ether3", "ether4", "field-ap", "ether1", "ether2"]
                                  + (["wlan2"] if dual else []))
            self.assertEqual(sum('ssid="fresh mesh" ' in s for s in lines), 1 + dual)
            self.assertTrue(all("wps-mode=disabled" in s for s in lines if "ssid=" in s))
            self.assertEqual(sum("wds-mode=dynamic-mesh" in s for s in lines), 1)
            self.assertEqual([s.split("key=")[1].split()[0] for s in lines if "shared-key=" in s],
                             ['"<CLIENT_PSK>"', '"<TRANSIT_PSK>"'])

    def test_ssids_match_live_names(self):
        from planner import normalize
        for row in self.rows:
            radios = [normalize(cmd)[0][3] for _, cmd, _ in build(row) if "ssid=" in cmd]
            self.assertEqual([r["ssid"] for r in radios if r["security-profile"] == "field-transit"],
                             ["fresh mesh-link"])
            for radio in radios:
                self.assertEqual(radio["hide-ssid"], "yes" if radio["security-profile"] == "field-transit" else "no")
                if radio["security-profile"] == "field-client":
                    self.assertEqual(radio["ssid"], "fresh mesh")

    def test_wan_default_deny(self):
        for row in self.rows:
            lines = [s for _, s, _ in build(row)]
            for stack in ("ip", "ipv6"):
                for chain in ("input", "forward"):
                    rules = [s for s in lines if s.startswith(f"/{stack} firewall filter add chain={chain} ")]
                    self.assertIn(f"chain={chain} action=drop ", rules[-1])
            self.assertTrue(all("in-interface=field-l2" in s and "<ENGINEER_IP>/32" in s
                                for s in lines if "8291" in s))
            self.assertTrue(all("out-interface=ether5" in s for s in lines if "masquerade" in s))
            self.assertEqual(sum(s.startswith("/ip dhcp-server add ") for s in lines),
                             int(row["id"] == 1))

    def test_unknown(self):
        for diff in (dict(id=True), dict(driver="wifi-qcom"), dict(role="candidate"),
                     dict(model="unverified"), dict(poe_out="ether4")):
            with self.assertRaises(ValueError):
                build(dict(self.rows[0], **diff))
