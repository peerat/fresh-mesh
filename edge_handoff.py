"""Исполняемая модель передачи роли. Нет транспорта, команд или записи RouterOS."""
from dataclasses import dataclass

from peer_edge import members

POOL = frozenset(range(100, 250))
WINDOW = 12  # секунды локального монотонного времени, только для модели


def positive(n):
    return type(n) is int and n > 0


@dataclass(frozen=True)
class Round:
    generation: int
    number: int
    boots: tuple  # отсортированные (ID, идентификатор загрузки)
    center: int
    links: tuple  # ID с линком ETH5
    renew: bool = False

    def __post_init__(self):
        if (not positive(self.generation) or not positive(self.number)
                or type(self.boots) is not tuple or type(self.links) is not tuple
                or any(type(pair) is not tuple for pair in self.boots)
                or any(not positive(b) for _, b in self.boots)
                or members(list(self.ids)) != self.ids
                or not positive(self.center) or self.center not in self.ids
                or any(not positive(n) or n not in self.ids for n in self.links)
                or tuple(sorted(set(self.links))) != self.links or type(self.renew) is not bool):
            raise ValueError('Неверный раунд')

    @property
    def ids(self):
        return tuple(n for n,_ in self.boots)

    @property
    def role(self):
        if len(self.ids)<2 or len(self.links)>1:
            return None
        return ('external',self.links[0]) if self.links else ('local',self.center)


@dataclass(frozen=True)
class Ack:
    node: int
    request: Round
    occupied: frozenset | None  # None означает потерю истории аренд


class Participant:
    """Один участник. boot уникален, отправители Ack аутентифицированы транспортом."""
    def __init__(self, node, boot, roster, generation=1, occupied=None):
        self.ids = members(roster)
        if not positive(node) or node not in self.ids or not positive(boot) or not positive(generation):
            raise ValueError('Участник')
        self.node, self.boot, self.generation = node, boot, generation
        self.occupied = None if occupied is None else set(occupied)
        self.last = self.now = self.expires = self.deadline = 0
        self.active = self.pending = self.committed = None
        self.free = set()

    def close(self):
        self.active = self.pending = self.committed = None
        self.free.clear()

    def tick(self, now):
        if type(now) is not int or now < self.now:
            self.close()
            raise ValueError('Нарушена монотонность времени')
        self.now = now
        if self.active and now >= self.expires:
            self.close()
        if self.pending and now >= self.deadline:
            self.pending = None

    def prepare(self, request, local_view, now, *, closed):
        """closed — результат независимого чтения обеих служб после остановки."""
        self.tick(now)
        if (request.ids!=self.ids or request.generation!=self.generation
                or dict(request.boots)[self.node]!=self.boot or request.number<self.last):
            return None
        if request.number==self.last:
            if request not in (self.pending,self.committed) or request!=local_view:
                self.close()
            return None
        self.last = request.number
        self.pending = None
        if request!=local_view or request.role is None:
            self.close()
            return None
        if request.renew and self.node==request.role[1]:
            if (self.active!=request.role or self.committed.boots!=request.boots
                    or self.committed.center!=request.center or closed is not False):
                self.close()
                return None
        else:
            if closed is not True:
                # Служба могла остаться включённой. Не выдаём подтверждение.
                return None
            self.close()
        self.pending = request
        self.deadline = now + WINDOW
        return Ack(self.node,request,None if self.occupied is None else frozenset(self.occupied))

    def commit(self, request, votes, local_view, now):
        self.tick(now)
        if self.pending!=request or self.node!=request.role[1]:
            return False
        if request!=local_view:
            self.close()
            return False
        if (any(not positive(a.node) or a.request!=request for a in votes)
                or tuple(sorted(a.node for a in votes))!=self.ids):
            return False
        if request.role[0]=='local':
            if self.occupied is None or any(
                    type(a.occupied) is not frozenset or
                    any(type(ip) is not int or ip not in POOL for ip in a.occupied)
                    for a in votes):
                return False
            # Только добавляем исключения. Аренды, выданные в ходе продления,
            # уже присутствуют в локальной базе и тоже должны остаться заняты.
            used = self.occupied.union(*(a.occupied for a in votes))
            if not POOL.difference(used):
                return False
            self.free = set(POOL.difference(used))
        self.active = request.role
        self.committed = request
        self.pending = None
        self.expires = self.deadline
        return True

    def allocate(self, now):
        self.tick(now)
        if self.active != ('local',self.node) or not self.free:
            return None
        ip = min(self.free)
        self.free.remove(ip)
        self.occupied.add(ip)
        return ip


def exercise():
    """Контрольная последовательность с потерей и повтором подтверждения."""
    ids = (1,2,3)
    nodes = {n:Participant(n,1,ids,occupied=[]) for n in ids}
    history = []
    def start(number,center,links,now):
        req=Round(1,number,tuple((i,nodes[i].boot) for i in ids),center,links)
        acks=[p.prepare(req,req,now,closed=True) for p in nodes.values()]
        return req,[a for a in acks if a is not None]

    def record(event, expected):
        active=[p.active for p in nodes.values() if p.active]
        if active != ([expected] if expected else []):
            raise RuntimeError('Нарушение исключительности роли')
        history.append(dict(event=event,active=expected))

    first,ack=start(1,1,(),0)
    nodes[1].commit(first,ack,first,1)
    record('initial',('local',1))
    ip=nodes[1].allocate(1)
    second,grant=start(2,3,(),2)
    nodes[3].commit(second,grant[:-1],second,3)
    record('lost-ack',None)
    nodes[1].commit(first,ack,first,3)
    record('delayed-old-grant',None)
    nodes[3].commit(second,grant,second,4)
    record('handoff',('local',3))
    if ip is None or ip in nodes[3].free or nodes[3].allocate(4) in (ip,None):
        raise RuntimeError('Защита аренды')
    third,grant=start(3,3,(2,),5)
    nodes[2].commit(third,grant,third,6)
    record('external',('external',2))
    nodes[2].tick(5+WINDOW)
    record('watchdog',None)
    start(4,3,(1,2),18)
    record('conflict',None)
    nodes[3]=Participant(3,2,ids)
    fourth,grant=start(5,2,(),20)
    nodes[2].commit(fourth,grant,fourth,21)
    record('lost-lease-history',None)
    return dict(applied=False,simulation=True,history=history)
