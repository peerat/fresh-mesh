"""Контроллер прямой пары. Один переход на свежий совместный опрос."""
from dataclasses import dataclass
from math import isfinite
import time
from edge_lab import decide, prepare, gate, CHECKS, MORE

NODES = (1, 2)


@dataclass(frozen=True)
class Step:
    action: str
    node: int = 0


class Controller:
    def __init__(self, *, trusted=(), up=2., down=10., gap=3.):
        if any(not isfinite(x) or x <= 0 for x in (up, down, gap)):
            raise ValueError("Нужны положительные интервалы")
        self.trusted = frozenset(trusted)
        if any(type(n) is not int or n not in NODES for n in self.trusted):
            raise ValueError("Неизвестный вход")
        self.blocked = False
        self.up, self.down, self.gap = up, down, gap
        self.reset()

    def reset(self):
        self.last = self.since = self.target = None

    def tick(self, read_pair, *, clock=time.monotonic):
        start = clock()
        try:
            pair = read_pair()
            now = clock()
            if not 0 <= now - start <= self.gap:
                raise ValueError("Долгий опрос")
            return self.observe(pair, now)
        except Exception:
            self.reset()
            return Step("isolate")

    def observe(self, pair, now):
        # Время задаёт локальный монотонный таймер, а не часы плат.
        if self.blocked or not isfinite(now) or (self.last is not None and now <= self.last):
            self.reset()
            return Step("isolate")
        if self.last is not None and now - self.last > self.gap:
            self.reset()
        if not isinstance(pair, dict) or set(pair) != set(NODES) or any(not isinstance(s, dict) or "wan_link" not in s for s in pair.values()):
            self.reset()
            return Step("isolate")
        links = [n for n in NODES if pair[n]["wan_link"]]
        ready = len(links) == 1 and links[0] in self.trusted
        action = decide(pair, ready=ready, stable_empty=True)
        if action in ("stop_and_isolate", "isolate_uplinks"):
            self.reset()
            return Step("isolate")
        owner = next((n for n in NODES if pair[n]["wan_link"]), 0)
        opened = [n for n in NODES if pair[n]["active5"]]
        # Пропадание одной платы не даёт право запускать DHCP на другой.
        if (owner and not ready) or not known_services(pair):
            self.reset()
            return Step("isolate")
        clean = not any(pair[n][k] for n in NODES for k in CHECKS if k != "wan_link")
        key = (owner, pair[1]["transit"], action, clean)
        if self.target != key:
            self.since = now
            self.target = key
        self.last = now
        if action == "stop_local_services":
            return Step("quiet")
        if owner:
            if opened == [owner]:
                return Step("external", owner)
            return Step("open", owner) if now - self.since >= self.up else Step("wait")
        if any(pair[2][k] for k in ("dhcp", "watch")) or pair[1]["dhcp"] > 1:
            return Step("quiet")
        if any(pair[n][k] for n in NODES for k in ("wan_client", "nat", "watch")) or pair[2]["gateway"] or pair[2]["dns"]:
            return Step("quiet")
        if pair[1]["dhcp"] == pair[1]["gateway"] == pair[1]["dns"] == 1:
            return Step("local", 1)
        if any(pair[1][k] for k in ("dhcp", "gateway", "dns")):
            return Step("quiet")
        return Step("start", 1) if now - self.since >= self.down else Step("wait")


def known_services(pair):
    for n in NODES:
        s = pair[n]
        if any(s[k] for k in ("job", "relay", "ra", "dhcp6")):
            return False
        if s["dhcp"] != s["primary"] + s["reserve"] or s["dhcp"] > 1:
            return False
        if s["primary" if n == 2 else "reserve"]:
            return False
        if s["wan_client"] != s["client5"] or s["nat"] != s["masq5"]:
            return False
        if max(s["wan_client"], s["nat"], s["watch"], s["gateway"], s["dns"]) > 1:
            return False
    return True


def isolate(controller, driver, clock):
    controller.reset()
    controller.blocked = True
    driver.apply(Step("isolate"))
    start = clock()
    pair = driver.read_pair()
    keys = (set(CHECKS) - {"wan_link"}) | {"mesh5", "bridge5", "active5"}
    if (not 0 <= clock() - start <= controller.gap or set(pair) != set(NODES)
            or any(set(s) != set(CHECKS) | set(MORE)
                   or any(type(v) is not int or v < 0 for v in s.values())
                   or any(s[k] for k in keys) for s in pair.values())
            or not known_services(pair)):
        raise RuntimeError("Изоляция не подтверждена. Отключите оба ETH5")
    controller.blocked = False


def cycle(controller, driver, *, clock=time.monotonic):
    """При неподтверждённой изоляции требуется отдельная проверка оператором."""
    if controller.blocked:
        raise RuntimeError("После сбоя изоляции требуется проверка обеих плат")
    step = controller.tick(driver.read_pair, clock=clock)
    if step.action in ("wait", "local", "external"):
        return step
    if step.action == "isolate":
        isolate(controller, driver, clock)
        return step
    try:
        driver.apply(step)
        check = controller.tick(driver.read_pair, clock=clock)
        expected = {"open": Step("external", step.node), "start": Step("local", 1),
                    "quiet": Step("wait")}
        if check != expected[step.action]:
            raise RuntimeError("Переход не подтверждён")
    except Exception:
        isolate(controller, driver, clock)
        raise
    return step


def commands(step, node):
    """Команды для проверенного профиля ports-v2. Не запускать без проверки платы."""
    if node not in NODES:
        raise ValueError("Узел вне пары")
    close = gate(node, node)[1]
    if step == Step("isolate"):
        return [close, *prepare(node)]
    if step == Step("quiet"):
        return prepare(node)
    if step == Step("start", 1):
        return [] if node == 2 else [
            '/ip address enable [find where interface=field-l2 and comment="FIELD-01-gateway-primary" and address="10.77.33.1/24"]',
            '/ip dns set allow-remote-requests=yes',
            '/ip dhcp-server enable [find where name=field-dhcp and interface=field-l2 and comment="FIELD-01-dhcp-server"]']
    if step.action == "open" and step.node in NODES:
        return gate(node, step.node)[:1]
    raise ValueError("Нет операции записи")


def check_baseline(node, state):
    """Допуск только штатного ports-v2 с включёнными NAT и WAN-клиентом."""
    if node not in NODES or set(state) != set(CHECKS) | set(MORE):
        raise ValueError("Неполное исходное состояние")
    expected = dict.fromkeys((set(CHECKS) - {"wan_link"}) |
                             {"primary", "reserve", "client5", "masq5",
                              "active5", "mesh5", "bridge5"}, 0)
    expected.update(dhcp=int(node == 1), primary=int(node == 1), gateway=int(node == 1),
                    watch=int(node == 2), dns=1, nat=1, masq5=1, wan_client=1, client5=1)
    if any(type(state[k]) is not int or state[k] != v for k, v in expected.items()):
        raise ValueError("Нужен новый план возврата для изменённого профиля")


def rollback(node):
    """Только исходный профиль ports-v2, после проверки изоляции обеих плат."""
    if node not in NODES:
        raise ValueError("Узел вне пары")
    lines = [
        '/ip firewall nat enable [find where action=masquerade and chain=srcnat and out-interface=ether5 and comment="defconf: masquerade" and disabled=yes]',
        '/ip dhcp-client enable [find where interface=ether5 and comment=defconf]',
        '/ip dns set allow-remote-requests=yes',
    ]
    if node == 1:
        return lines[:2] + commands(Step("start", 1), 1)
    return lines + ['/system scheduler enable [find where name=fresh-watch02]']
