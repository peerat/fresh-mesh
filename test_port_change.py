import unittest

import island
import pair_transport
import port_change


class PortChange(unittest.TestCase):
    def test_migration(self):
        for n in (1, 2):
            commands = port_change.commands(n)
            self.assertEqual(commands, port_change.commands(n))
            self.assertTrue(commands[0].startswith("/system scheduler disable "))
            self.assertTrue(commands[-1].startswith("/system scheduler enable "))
            self.assertIn("interface=ether5", commands[1])
            self.assertIn("transport-ether2", commands[2])
            self.assertIn("interface=ether4", commands[-3])
            self.assertEqual(sum("firewall filter set" in c and c.endswith("=ether5") for c in commands), 5)
            self.assertFalse(any("poe-out" in c or "ether3" in c for c in commands))
        with self.assertRaises(ValueError):
            port_change.commands(3)

    def test_automations_only_monitor_transport(self):
        for script in (island.checker(), pair_transport.rapid_body(reset_peer=True)):
            for number in (1, 2):
                self.assertIn(f"get ether{number} running", script)
            for number in (3, 4, 5):
                self.assertNotIn(f"ether{number}", script)
