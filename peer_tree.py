"""Офлайн-модель выбора корня и корневых портов по векторам приоритета RSTP.

В каждом раунде сосед сообщает корневой Bridge ID, стоимость пути и собственный
Bridge ID. При одной линии между соседями сравнение номеров портов избыточно.
Все узлы одновременно заменяют свои объявления по итогам прошлого раунда.
Моделируется итог для статичного двустороннего графа после истечения старых
объявлений. Таймеры, потеря сообщений и переходы состояний портов не входят
в расчёт. Отсутствие петель при реальном переключении этим не доказано.
"""


def converge(nodes, edges, *, directional=False):
    """nodes — ID узла → уникальный целый Bridge ID, edges — тройки (a, b, cost).

    При directional=True четвёрки (a, b, стоимость порта a, стоимость порта b).
    roots и parents содержат ID узлов. rounds включает раунд подтверждения.
    Пары forwarding и alternate обозначают линии, а не отдельные порты.
    """
    if not isinstance(nodes, dict) or not nodes:
        raise ValueError("Нужен хотя бы один узел")
    if any(type(n) is not int or not 1 <= n <= 89 for n in nodes):
        raise ValueError("ID узла вне диапазона 1–89")
    if (any(type(bid) is not int for bid in nodes.values())
            or len(set(nodes.values())) != len(nodes)):
        raise ValueError("Нужны уникальные целочисленные Bridge ID")
    if not isinstance(edges, (list, tuple)):
        raise ValueError("Нужен список линий")

    neighbors = {n: {} for n in sorted(nodes)}
    links = set()
    for edge in edges:
        if not isinstance(edge, (list, tuple)) or len(edge) != (4 if directional else 3):
            raise ValueError("Нужны два ID и стоимость каждого конца либо общая стоимость")
        a, b, cost = edge[:3]
        reverse = edge[3] if directional else cost
        if (type(a) is not int or type(b) is not int
                or a not in nodes or b not in nodes or a == b):
            raise ValueError("Недопустимая пара узлов")
        if any(type(c) is not int or c <= 0 for c in (cost,reverse)):
            raise ValueError("Стоимость линии должна быть целой и положительной")
        if b in neighbors[a]:
            raise ValueError("Повтор линии")
        neighbors[a][b], neighbors[b][a] = cost, reverse
        links.add((min(a, b), max(a, b)))

    # Вектор решения — (Bridge ID корня, стоимость, Bridge ID отправителя).
    # Стартовые объявления предполагают, что каждый мост сам является корнем.
    state = {n: (nodes[n], 0, nodes[n]) for n in neighbors}
    for rounds in range(1, len(nodes) + 1):
        new = {}
        for n, peers in neighbors.items():
            best = (nodes[n], 0, nodes[n])
            for peer, metric in peers.items():
                root, distance, _ = state[peer]
                best = min(best, (root, distance + metric, nodes[peer]))
            new[n] = best
        if new == state:
            break
        state = new
    else:
        # Любой кратчайший путь прост и содержит не более N−1 рёбер.
        raise RuntimeError("Не достигнуто согласие за N раундов")

    by_bid = {bid: n for n, bid in nodes.items()}
    roots, costs, parents, active = {}, {}, {}, set()
    for n, (root, distance, sender) in state.items():
        roots[n] = by_bid[root]
        costs[n] = distance
        parent = None if sender == nodes[n] else by_bid[sender]
        parents[n] = parent
        if parent is not None:
            active.add((min(n, parent), max(n, parent)))
    return dict(parents=parents, roots=roots, costs=costs, rounds=rounds,
                forwarding=sorted(active), alternate=sorted(links - active))
