"""Без записи. Решения по полным снимкам, без полномочий на переключение."""
from dataclasses import dataclass

import peer_discovery as discovery


def members(ids):
    if (not isinstance(ids, (list, tuple)) or not ids or
            any(type(i) is not int or not 1 <= i <= 89 for i in ids)
            or len(set(ids)) != len(ids)):
        raise ValueError('Неверный состав')
    return tuple(sorted(ids))


@dataclass(frozen=True)
class Report:
    node: int
    link: bool
    dhcp: bool
    opened: bool


def proposal(ids, owner, root, reports):
    """Единое правило для всех участников. Отсутствие отчёта не равно link=no."""
    ids = members(ids)
    if type(owner) is not int or owner not in ids:
        raise ValueError('Нет владельца пула')
    if len(ids) < 2 or type(root) is not int or root not in ids:
        return 'isolated', None
    if (any(type(r.node) is not int or any(type(v) is not bool for v in
            (r.link, r.dhcp, r.opened)) for r in reports)
            or tuple(sorted(r.node for r in reports)) != ids):
        return 'incomplete', None
    links = [r.node for r in reports if r.link]
    if len(links) > 1:
        return 'conflict', None
    return ('external', links[0]) if links else ('local', owner)


def observed(reports):
    return sorted([('local', r.node) for r in reports if r.dhcp] +
                  [('external', r.node) for r in reports if r.opened])


class Window:
    """Два соседних полных раунда. Обрыв не подтверждает отключение сервиса."""
    def __init__(self, ids, owner):
        self.ids = members(ids)
        self.owner = owner
        self.previous = None
        self.last = 0

    def step(self, epoch, root, reports, topology):
        if type(epoch) is not int or epoch <= self.last:
            self.previous = None
            raise ValueError('Повтор или нарушение порядка раундов')
        mode, target = proposal(self.ids, self.owner, root, reports)
        current = observed(reports)
        key = (topology, root, mode, target)
        stable = self.last + 1 == epoch and self.previous == key
        self.last = epoch
        self.previous = None
        if target is None:
            phase = 'hold'
        elif current and current != [(mode, target)]:
            phase = 'close-first'
        else:
            self.previous = key
            phase = ('matching' if current else 'candidate') if stable else 'confirm'
        return dict(center=root, mode=mode, target=target, phase=phase,
                    observed=current, applied=False)


def simulate(data):
    if set(data) != {'members', 'owner', 'frames'} or not isinstance(data['frames'], list) or not data['frames']:
        raise ValueError('Нужны состав, владелец и раунды')
    window = Window(data['members'], data['owner'])
    out = []
    for f in data['frames']:
        if set(f) != {'round', 'edges', 'reports'}:
            raise ValueError('Неполный раунд')
        links = [(a,b,'wds',cost) for a,b,cost in f['edges']]
        groups = discovery.plan(window.ids, links)
        root = groups[0]['root'] if len(groups) == 1 else None
        reports = [Report(*row) for row in f['reports']]
        out.append(window.step(f['round'], root, reports, tuple(sorted(links))))
    return out
