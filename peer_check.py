"""Сверка снимков изолированного RSTP с ожидаемой топологией."""
import argparse
from itertools import combinations
from pathlib import Path
import re

from peer_bpdu import fields_from, inspect_port
from peer_tree import converge


def bridge_id(value):
    if not re.fullmatch(r'0x[0-9a-fA-F]{1,4}\.(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}', value):
        raise ValueError('Неверный Bridge ID.')
    return int(value.replace('.', '').replace(':', ''), 16)


def check(bridges, ports, links, *, adaptive=False):
    info = {n: fields_from(v) for n, v in bridges.items()}
    ids = {n: bridge_id(v.get('bridge-id', '')) for n, v in info.items()}
    links = list(links)
    expected = {(a, b) for a, b in links} | {(b, a) for a, b in links}
    if set(ports) != expected:
        raise ValueError('Состав портов расходится с ожидаемыми линиями.')
    costs = {}
    for key, raw in ports.items():
        value = fields_from(raw).get('actual-path-cost', '')
        if not re.fullmatch(r'[0-9]{2,3}', value):
            raise ValueError('Не определена стоимость WDS.')
        costs[key] = int(value)
        if not (50 <= costs[key] <= 150 if adaptive else costs[key] == 100):
            raise ValueError('Стоимость не соответствует профилю.')
    tree = converge(ids, [(a, b, costs[a,b], costs[b,a]) for a,b in links], directional=True)
    for n, meta in info.items():
        peers = [b for a, b in expected if a == n]
        root = tree['roots'][n]
        if (meta.get('state') != 'enabled' or meta.get('port-count') != str(len(peers))
                or bridge_id(meta.get('root-bridge-id', '')) != ids[root]
                or meta.get('root-path-cost') != str(tree['costs'][n])
                or meta.get('root-bridge') != ('yes' if n == root else 'no')):
            raise ValueError(f'Узел {n} расходится с расчётом дерева.')
        seen = set()
        root_port = 'none'
        for peer in peers:
            raw = ports[n, peer]
            port = fields_from(raw)
            name = port.get('interface', '')
            if not name or name in seen or name == 'none' or len(name.split()) != 1:
                raise ValueError(f'Неоднозначная привязка порта на {n}.')
            seen.add(name)
            winner = min((n, peer), key=lambda i: (tree['costs'][i], ids[i]))
            if winner == n:
                role = 'designated-port'
            elif tree['parents'][n] == peer:
                role = 'root-port'
                root_port = name
            else:
                role = 'alternate-port'
            if (inspect_port(raw, blocked=role == 'alternate-port', cost=costs[n,peer]) != role
                    or bridge_id(port.get('designated-bridge-id', '')) != ids[winner]
                    or port.get('designated-cost') != str(tree['costs'][winner])):
                raise ValueError(f'Не подтверждена роль {role} на {n} к {peer}.')
        if meta.get('root-port') != root_port:
            raise ValueError(f'Неверный корневой порт на {n}.')
    return tree


def complete_graph(folder, nodes, *, adaptive=False):
    links = list(combinations(nodes, 2))
    return check({i: (folder / f'bridge-{i}.txt').read_text() for i in nodes},
                 {(i, j): (folder / f'{i}-{j}.txt').read_text()
                  for i in nodes for j in nodes if i != j}, links, adaptive=adaptive)


def triangle(folder, *, adaptive=False):
    return complete_graph(folder, (1, 2, 3), adaptive=adaptive)


def root_loss(before, after, *, adaptive=False):
    """Проверить переход резервной линии в forwarding при исчезновении корня."""
    old = triangle(before, adaptive=adaptive)
    root = old['roots'][1]
    survivors, = old['alternate']
    if root in survivors:
        raise ValueError('Резервная линия не соединяет оставшиеся узлы.')
    new = complete_graph(after, survivors, adaptive=adaptive)
    for n in survivors:
        path = f'bridge-{n}.txt'
        def identity(folder):
            return bridge_id(fields_from((folder / path).read_text()).get('bridge-id', ''))
        if identity(before) != identity(after):
            raise ValueError(f'Изменился Bridge ID узла {n}.')
    if new['forwarding'] != [survivors]:
        raise ValueError('Резервная линия не активна.')
    return root, new['roots'][survivors[0]], survivors


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--adaptive',action='store_true',help='Проверять стоимость каждого входящего порта от 50 до 150')
    parser.add_argument('directory', type=Path)
    parser.add_argument('--after-root-loss', type=Path, help='Снимки оставшейся пары')
    args = parser.parse_args()
    try:
        if args.after_root_loss:
            old, new, link = root_loss(args.directory, args.after_root_loss, adaptive=args.adaptive)
            print(f'Смена корня {old} → {new}, активирован резерв {link}')
        else:
            result = triangle(args.directory, adaptive=args.adaptive)
            print('Активные линии', result['forwarding'], 'резерв', result['alternate'])
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
