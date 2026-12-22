"""Одноразовая проба канала. Локальные часы — только uptime, срок не продлевается."""
from dataclasses import dataclass, field
import hashlib
import json
import re


@dataclass(frozen=True)
class Plan:
    generation: int
    # node, fingerprint платы, fingerprint исходного профиля
    members: tuple
    target: int
    home: int = 2462
    prepare: int = 25
    ttl: int = 45

    def __post_init__(self):
        if (type(self.generation) is not int or self.generation < 1 or
                type(self.members) is not tuple or len(self.members) < 2 or
                type(self.target) is not int or type(self.home) is not int or
                not {self.target, self.home} <= {2412, 2437, 2462} or self.target == self.home
                or type(self.prepare) is not int or type(self.ttl) is not int
                or not 10 <= self.prepare <= self.ttl - 15 or self.ttl > 90):
            raise ValueError('Недопустимый план')
        seen = set()
        prev = 0
        for row in self.members:
            if type(row) is not tuple or len(row) != 3:
                raise ValueError('Неверная запись узла')
            node, board, config = row
            if (type(node) is not int or node <= prev or
                    not isinstance(board, str) or not isinstance(config, str) or board in seen or
                    not all(re.fullmatch('[0-9a-f]{64}', x) for x in (board, config))):
                raise ValueError('Повтор платы, неверная привязка или порядок ID')
            prev = node
            seen.add(board)

    @property
    def digest(self):
        return hashlib.sha256(json.dumps(vars(self), sort_keys=True).encode()).hexdigest()

    @property
    def ids(self):
        return {row[0] for row in self.members}


def channel_plan(channel, roster, *, generation, ready, wired, cooldown_seconds,
                 client_clear, rollback_ready):
    """Переход от оценки измерений к плану. Не выдаёт команды записи."""
    from radio_policy import propose
    step = propose(channel, {}, members={row[0] for row in roster}, generation=generation,
                   ready=ready, wired=wired, cooldown_seconds=cooldown_seconds,
                   client_clear=client_clear, rollback_ready=rollback_ready)
    if step['action'] != 'trial_channel':
        return None
    return Plan(generation, roster, step['mhz'], home=step['current'])


@dataclass
class Member:
    """Модель локального исполнителя. Журнал хранится между перезапусками."""
    identity: tuple
    journal: dict
    trusted_members: tuple
    frequency: int = 2462
    phase: str = 'home'
    plan: Plan | None = None
    started: int = 0
    last: int = 0
    signals: dict = field(default_factory=dict)

    def arm(self, plan, now, *, wired, guarded, clear):
        if (plan.members != self.trusted_members or self.phase != 'home' or self.frequency != plan.home or self.identity not in plan.members
                or self.journal.get('pending') or plan.generation <= self.journal.get('closed', 0)
                or not all(x is True for x in (wired, guarded, clear)) or type(now) is not int or now < 0):
            return False
        self.journal.update(closed=plan.generation, pending=plan.home)
        self.plan, self.started, self.last = plan, now, now
        self.phase = 'ready'
        self.signals.clear()
        return True

    def restore(self, writable=True):
        self.signals.clear()
        self.plan = None
        self.phase = 'recover'
        if writable:
            self.frequency = self.journal.pop('pending', self.frequency)
            self.phase = 'home'

    def tick(self, now, received, *, healthy=True, writable=True):
        # received — только свежие ответы от аутентифицированных соседей за этот такт.
        p = self.plan
        if not p:
            if self.journal.get('pending'):
                self.restore(writable)
            return
        if (healthy is not True or type(now) is not int or now < self.last or now-self.started >= p.ttl or
                (self.phase != 'active' and now-self.started >= p.prepare)):
            self.restore(writable)
            return
        self.last = now
        peers = p.ids - {self.identity[0]}
        digest = p.digest
        self.signals = {n: msg[1] for n, msg in received.items()
                        if type(n) is int and n in peers and isinstance(msg, tuple)
                        and len(msg) == 2 and msg[0] == digest
                        and msg[1] in ('ready', 'vote', 'active')}
        if set(self.signals) != peers:
            if self.phase == 'active':
                self.restore(writable)
            return
        states = set(self.signals.values())
        if self.phase == 'ready' and states <= {'ready','vote','active'}:
            self.phase = 'vote'
        elif self.phase == 'vote' and states <= {'vote','active'}:
            if not writable:
                self.restore(False)
                return
            self.frequency, self.phase = p.target, 'active'
        elif self.phase == 'active' and (not states <= {'vote','active'} or
                                         (now-self.started >= p.prepare and states != {'active'})):
            self.restore(writable)


def simulate(count, fault='none'):
    if type(count) is not int or not 2 <= count <= 89 or fault not in ('none','partition','late','reboot','loss'):
        raise ValueError('Проверьте состав и отказ')
    rows = tuple((i, f'{i:064x}', f'{i+100:064x}') for i in range(1, count+1))
    plan = Plan(1, rows, 2412)
    nodes = [Member(row, {}, rows) for row in rows]
    for node in nodes:
        node.arm(plan, 0, wired=True, guarded=True, clear=True)
    digest = plan.digest
    trace = []
    for t in range(plan.ttl + 2):
        sent = {m.identity[0]: (digest, m.phase) for m in nodes if m.plan}
        for node in nodes:
            n = node.identity[0]
            if fault == 'reboot' and n == count and t == 5:
                node = Member(node.identity, node.journal, rows, frequency=node.frequency)
                nodes[n-1] = node
            inbox = sent.copy()
            if fault == 'partition' and t >= 5:
                inbox = {} if n == count else {i:v for i,v in sent.items() if i != count}
            if fault == 'late' and t < plan.prepare:
                inbox.pop(count, None)
            if fault == 'loss' and n == count and t >= 1:
                inbox = {}
            node.tick(t, inbox)
        summary = {state: sum(m.phase == state for m in nodes)
                   for state in ('ready','vote','active','home','recover')}
        if not trace or trace[-1]['counts'] != summary:
            trace.append(dict(second=t,counts=summary))
    return dict(trace=trace, all_home=all(m.phase == 'home' and m.frequency == plan.home
                                         and not m.journal.get('pending') for m in nodes))
