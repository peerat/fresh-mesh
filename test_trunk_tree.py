import unittest

import peer_profile
import trunk_tree as t


class Trunks(unittest.TestCase):
    def test_layouts(self):
        layouts = list(t.cablings())
        self.assertEqual(len(set(layouts)), 51)
        self.assertEqual(t.check_all()['cases'], 2448)

    def test_cable_between_leaves_and_fallback(self):
        for a in t.TRUNKS:
            for b in t.TRUNKS:
                state = t.solve([((2, a), (3, b))], t.PAIRS, t.NODES)
                self.assertEqual(state['parents'][3], 2)
        self.assertEqual(t.solve([], t.PAIRS, t.NODES)['parents'][3], 1)

    def test_role_template(self):
        import fleet
        devices = {n:dict(model=next(iter(fleet.PROFILES)), radio=f'02:00:00:00:00:0{n}')
                   for n in t.NODES}
        for n in t.NODES:
            text = peer_profile.render(n, devices, trunks=True)
            self.assertNotIn('field-ap', text)
            self.assertIn(f'wds-default-cost={t.radio_cost(n)} ', text)
            for k in (1, 5):
                self.assertIn(f'interface=ether{k} edge=no path-cost=10 ', text)
            for k in (2, 3, 4):
                self.assertIn(f'interface=ether{k} edge=yes bpdu-guard=yes ', text)
        with self.assertRaises(ValueError):
            peer_profile.render(1, devices, trunks=True, adaptive=True)


class IsolatedStage(unittest.TestCase):
    def test_no_client_or_maintenance_port_in_test_bridge(self):
        import trunk_stage
        for node in t.NODES:
            phases = trunk_stage.phases(node)
            commands = '\n'.join(cmd for phase in phases.values() for cmd in phase)
            self.assertNotRegex(commands, r'ether[234]|wlan2|/ip |field-ap')
            self.assertEqual(commands.count('/interface bridge port add '), 2)
            self.assertEqual(phases['radio'], ['/interface wireless enable wlan1'])
            self.assertIn('/interface wireless disable wlan1', phases['detach'])
            self.assertEqual(commands.count('/interface wireless wds remove '),
                             0 if node == 2 else 2)
            for port in (1, 5):
                self.assertIn(f'interface=ether{port} bridge={trunk_stage.BRIDGE} edge=no', commands)
            self.assertIn(f'wds-default-cost={t.radio_cost(node)} ', commands)


class TrunkClients(unittest.TestCase):
    def test_management_and_radios(self):
        import trunk_clients
        for node in (2, 3):
            commands = '\n'.join(trunk_clients.remote(node))
            self.assertNotRegex(commands, r'ether[145]|wlan1|field-ap|FM-trunk-maint')
            self.assertEqual('wlan2' in commands, node == 2)
            for k in (2, 3):
                self.assertIn(f'interface=ether{k} comment=FIELD-{node:02}-lan-ether{k}', commands)
            self.assertIn('interface=br-fm-trunks', commands)
        with self.assertRaises(ValueError):
            trunk_clients.remote(1)

    def test_finish_only_transfers_remaining_ports(self):
        import trunk_clients
        for node in t.NODES:
            plan = trunk_clients.finish(node)
            self.assertEqual(plan[0], '/ip service set ssh available-from=10.77.33.2/32')
            self.assertNotRegex('\n'.join(plan), r'ether[15]|wlan|/system reboot')
            self.assertEqual(sum('mesh disable' in cmd for cmd in plan), 1)
            for port in (2, 3, 4):
                tag = f'interface=ether{port} comment=FIELD-{node:02}-lan-ether{port}'
                combined = ([] if node == 1 else trunk_clients.remote(node)) + plan
                self.assertEqual(sum(tag in cmd for cmd in combined), 1)
                self.assertEqual(sum(f'interface=ether{port} and mesh=field-l2' in cmd
                                     for cmd in combined), 1)
        for invalid in (True, 0, 4, '01'):
            with self.assertRaises(ValueError):
                trunk_clients.finish(invalid)


class UplinkRoot(unittest.TestCase):
    def test_triangle_03(self):
        import trunk_stage as stage
        state = t.solve([], t.PAIRS, (3, 1, 2))
        self.assertEqual(state['parents'], {1: 3, 2: 3, 3: None})
        for n, roles in {1: ('root', 'designated'), 2: ('root', 'alternate'),
                         3: ('designated', 'designated')}.items():
            cost = t.radio_cost(n)
            raw = ('state: enabled\nroot-bridge-id: 0x7000.02:77:35:00:00:03\n'
                   f'root-path-cost: {state["costs"][n]}\n')
            for role in roles:
                active = 'no' if role == 'alternate' else 'yes'
                raw += (f'===WDS===\nstatus: in-bridge\nrole: {role}-port\n'
                        f'edge-port: no\nsending-rstp: yes\ntx-rx-bpdu: 2/2\n'
                        f'learning: {active}\nforwarding: {active}\nactual-path-cost: {cost}\n')
            self.assertEqual(stage.check_radio(n, raw, root=3), sorted(r+'-port' for r in roles))
            with self.assertRaises(ValueError):
                stage.check_radio(n, raw)
            if n == 2:
                with self.assertRaises(ValueError):
                    stage.check_radio(n, raw.replace('forwarding: no', 'forwarding: yes'), root=3)
