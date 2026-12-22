import unittest
from itertools import permutations

from peer_check import check


def bid(n):
    return f'0x8000.02:FE:AC:CE:20:0{n}'


def sample(order):
    a, b, c = order
    def identity(n):
        return bid(order.index(n) + 1)
    bridges, ports = {}, {}
    for i in order:
        bridges[i] = f"""state: enabled
bridge-id: {identity(i)}
root-bridge-id: {identity(a)}
root-bridge: {'yes' if i == a else 'no'}
root-path-cost: {0 if i == a else 100}
root-port: {'none' if i == a else 'wds'+str(a)}
port-count: 2"""
    for i, j in permutations(order, 2):
        blocked = (i, j) == (c, b)
        winner = a if a in (i, j) else b
        role = 'alternate-port' if blocked else 'root-port' if j == a else 'designated-port'
        ports[i, j] = f"""interface: wds{j}
status: in-bridge
role: {role}
edge-port: no
sending-rstp: yes
learning: {'no' if blocked else 'yes'}
forwarding: {'no' if blocked else 'yes'}
actual-path-cost: 100
designated-bridge-id: {identity(winner)}
designated-cost: {0 if winner == a else 100}
tx-rx-bpdu: 3/4"""
    return bridges, ports


LINKS = [(1, 2), (1, 3), (2, 3)]


class Triangle(unittest.TestCase):
    def test_orders(self):
        for order in permutations((1, 2, 3)):
            result = check(*sample(order), LINKS)
            self.assertEqual(result['alternate'], [tuple(sorted(order[1:]))])

    def test_reject(self):
        for index, key, old, new in [
                (1, (3, 2), 'forwarding: no', 'forwarding: yes'),
                (1, (3, 2), 'alternate-port', 'root-port'),
                (1, (3, 2), 'wds2', 'wds1'),
                (1, (3, 2), bid(2), bid(3)),
                (0, 2, 'wds1', 'wds3'),
                (0, 3, bid(1), bid(2)),
                (0, 3, 'port-count: 2', 'port-count: 3')]:
            data = sample((1, 2, 3))
            data[index][key] = data[index][key].replace(old, new)
            with self.subTest(old=old), self.assertRaises(ValueError):
                check(*data, LINKS)

    def test_missing_port(self):
        bridges, ports = sample((1, 2, 3))
        del ports[3, 2]
        with self.assertRaises(ValueError):
            check(bridges, ports, LINKS)

    def test_root_loss(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from peer_check import root_loss

        with TemporaryDirectory() as tmp:
            before, after = Path(tmp), Path(tmp) / 'pair'
            after.mkdir()
            bridges, ports = sample((1, 2, 3))
            for i, data in bridges.items():
                (before / f'bridge-{i}.txt').write_text(data)
            for (i, j), data in ports.items():
                (before / f'{i}-{j}.txt').write_text(data)
            for i in (2, 3):
                data = bridges[i - 1].replace(bid(2), bid(3)).replace(bid(1), bid(2))
                data = data.replace('wds1', 'wds2').replace('port-count: 2', 'port-count: 1')
                (after / f'bridge-{i}.txt').write_text(data)
                j = 5 - i
                data = ports[i - 1, j - 1].replace(bid(1), bid(2))
                (after / f'{i}-{j}.txt').write_text(data.replace(f'wds{j-1}', f'wds{j}'))
            self.assertEqual(root_loss(before, after), (1, 2, (2, 3)))
            path = after / 'bridge-3.txt'
            path.write_text(path.read_text().replace(bid(3), bid(4)))
            with self.assertRaisesRegex(ValueError, 'Bridge ID'):
                root_loss(before, after)
