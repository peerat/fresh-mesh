"""Детерминированная модель fresh mesh. Адреса представлены последним октетом /24."""
from collections import Counter
from dataclasses import dataclass


@dataclass
class Health:
    """Одна выборка — результат проверки только через собственный WAN."""
    online: bool = False
    consecutive: int = 0

    def sample(self, reachable):
        self.consecutive = 0 if reachable == self.online else self.consecutive + 1
        if self.consecutive >= (2 if self.online else 3):
            self.online = reachable
            self.consecutive = 0


def priority(node, online):
    if type(node) is not int or not 1 <= node <= 89:
        raise ValueError("ID вне диапазона")
    return (200 if online else 100) - node


def election(component, wan, multicast=True):
    """После сходимости. При потере всех объявлений каждый считает себя ведущим."""
    leaders = ([max(component, key=lambda n: priority(n, n in wan))]
               if multicast else sorted(component))
    return dict(nodes=sorted(component), masters=leaders,
                split_brain=len(leaders) > 1,
                internet=len(leaders) == 1 and leaders[0] in wan)


class Pools:
    def __init__(self):
        self.blocks = {}
        self.leases = {}  # (server, client) -> host

    def reserve(self, node, first, last):
        priority(node, False)
        if not 100 <= first <= last <= 249:
            raise ValueError("Диапазон вне клиентской сети")
        block = range(first, last + 1)
        if self.blocks.get(node) == block:
            return
        if node in self.blocks or any(set(block).intersection(b) for b in self.blocks.values()):
            raise ValueError("Изменение либо пересечение закреплённых пулов")
        self.blocks[node] = block

    def allocate(self, node, client, responding=()):
        key = (node, client)
        if key in self.leases:
            return self.leases[key]
        busy = set(self.leases.values()).union(responding)
        for host in self.blocks.get(node, ()):
            if host not in busy:
                self.leases[key] = host
                return host
        return None

    def renew(self, node, client, host, *, broadcast=True, authoritative=False):
        """Только известные аренды и чужие адреса вне пула активного сервера."""
        if self.leases.get((node, client)) == host:
            return "ACK"
        if host in self.blocks.get(node, ()):
            raise ValueError("Не моделируется неизвестный клиент внутри своего пула")
        return "NAK" if authoritative or not broadcast else "IGNORE"


def duplicates(hosts):
    return sorted(h for h, count in Counter(hosts).items() if count > 1)


def run():
    pools = Pools()
    for node, start in enumerate((100, 150, 200), 1):
        pools.reserve(node, start, start + 49)
    trio = [1, 2, 3]
    stages = []
    for name, groups, wan in [
        ("joined", [trio], {1, 2}),
        ("2+1", [[1, 2], [3]], {2}),
        ("1+1+1", [[1], [2], [3]], set()),
        ("rejoined", [trio], {3}),
    ]:
        parts = []
        for group in groups:
            part = election(group, wan)
            server, = part["masters"]
            part["dhcp"] = server
            part["lease"] = pools.allocate(server, f"{name}-{server}")
            parts.append(part)
        stages.append(dict(stage=name, parts=parts, conflicts=duplicates(pools.leases.values())))

    client = "joined-1"
    host = pools.leases[1, client]
    renewal = {
        "owner": pools.renew(1, client, host),
        "new_master_broadcast": pools.renew(3, client, host),
        "new_master_authoritative": pools.renew(3, client, host, authoritative=True),
        "new_master_unicast": pools.renew(3, client, host, broadcast=False),
    }
    # При слиянии у молчавшей статики из соседней части тот же IP.
    collision = duplicates([*pools.leases.values(), host])
    del pools.leases[1, client]
    renewal["after_expiry"] = pools.allocate(3, client)

    before = pools.leases.copy()
    try:
        pools.reserve(4, 210, 249)
    except ValueError:
        rejected = True
    else:
        rejected = False
    fourth = dict(overlap_rejected=rejected, previous_leases_unchanged=before == pools.leases,
                  isolated_lease=pools.allocate(4, "new"),
                  joined=election([1, 2, 3, 4], {4}))
    fourth["dhcp_ready"] = fourth["joined"]["masters"][0] in pools.blocks
    # Отдельный чистый стенд с резервом с первого запуска.
    fresh = Pools()
    for node, start in enumerate((100, 137, 174), 1):
        fresh.reserve(node, start, start + 36)
        fresh.allocate(node, str(node))
    old = fresh.leases.copy()
    fresh.reserve(4, 211, 249)
    fourth["new_kit_lease"] = fresh.allocate(4, "new")
    fourth["new_kit_preserved"] = old.items() <= fresh.leases.items()

    health = {n: Health() for n in trio}
    trace = []
    for reachable in [{1, 2}] * 3 + [{2}] * 2 + [set()] * 2 + [{3}] * 3:
        for n in trio:
            health[n].sample(n in reachable)
        stable = {n for n in trio if health[n].online}
        winner, = election(trio, stable)["masters"]
        trace.append(dict(probes=sorted(reachable), stable=sorted(stable),
                          master=winner, uplink=winner in reachable))

    saturation = Pools()
    saturation.reserve(1, 100, 149)
    attempts = [saturation.allocate(1, str(i)) for i in range(51)]
    unsafe_hosts = []
    for node in trio:
        isolated = Pools()
        isolated.reserve(node, 100, 249)
        unsafe_hosts.append(isolated.allocate(node, str(node)))
    return dict(
        simulation_only=True, stages=stages, renewal=renewal, fourth=fourth,
        wan_trace=trace, multicast_loss=election(trio, {1}, multicast=False),
        conflict_after_merge=collision,
        shared_pool_counterexample=duplicates(unsafe_hosts),
        exhaustion=dict(granted=len(saturation.leases), last=attempts[-1]),
    )
