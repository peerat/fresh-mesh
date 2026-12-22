"""Устойчивые состояния RSTP трёх плат с двумя магистральными портами."""
from itertools import combinations, permutations, product

from peer_tree import converge
from port_roles import TRUNKS

NODES = (1, 2, 3)
PAIRS = tuple(combinations(NODES, 2))
WIRE_COST = 10


def radio_cost(node):
    if node not in NODES:
        raise ValueError('Профиль проверяется только для 01–03')
    # Разность должна превышать цену кабеля между двумя соседями корня.
    return 100 + 30 * (node - 1)


def cablings(ports=tuple(product(NODES, TRUNKS))):
    """Перечислить физические соединения без повторного использования разъёма."""
    if not ports:
        yield ()
        return
    first, *rest = ports
    yield from cablings(rest)
    for i, second in enumerate(rest):
        if first[0] != second[0]:
            for tail in cablings(rest[:i] + rest[i+1:]):
                yield ((first, second),) + tail


def solve(wires, radios, order):
    # У параллельных линий к одному соседу выигрывает меньшая стоимость.
    # При равенстве решает port ID отправителя BPDU. Номер разъёма
    # победителя определяем на оборудовании, здесь проверяем тип пути.
    wired = {(a[0], b[0]) for a, b in wires}
    costs = [(a, b, WIRE_COST, WIRE_COST) for a, b in sorted(wired)]
    costs.extend((a, b, radio_cost(a), radio_cost(b))
                 for a, b in sorted(set(radios) - wired))
    state = converge({node: i for i, node in enumerate(order)}, costs, directional=True)
    active = set(state['forwarding'])
    # Независимый контроль компонент связности и отсутствия циклов.
    groups = {n: {n} for n in NODES}
    for a, b in sorted(active):
        if b in groups[a]:
            raise ValueError('Цикл пересылки')
        union = groups[a] | groups[b]
        for node in union:
            groups[node] = union
    if any(b not in groups[a] for a, b in wired | set(radios)):
        raise ValueError('Потеря пути')
    if len(active & wired) != min(len(wired), 2):
        raise ValueError('Проводной путь уступил радио')
    return state


def check_all():
    layouts = list(cablings())
    cases = 0
    for wires, mask, order in product(layouts, range(8), permutations(NODES)):
        radios = [edge for i, edge in enumerate(PAIRS) if mask & (1 << i)]
        solve(wires, radios, order)
        cases += 1
    return dict(layouts=len(layouts), cases=cases, wire_cost=WIRE_COST,
                radio_costs={n: radio_cost(n) for n in NODES}, applied=False)
