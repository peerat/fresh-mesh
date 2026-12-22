"""Временный опыт ETH5 на изолированной паре. Не исполняет команды."""
from edge_mode import quiet, next_action
from transparent import CHECKS, query, parse

TAG = "FIELD-edge-lab"
MORE = {
    "primary": '/ip dhcp-server print count-only where name=field-dhcp and interface=field-l2 and comment="FIELD-01-dhcp-server" and !disabled',
    "reserve": '/ip dhcp-server print count-only where name=fresh-island02 and interface=field-l2 and comment="FIELD-02-island" and !disabled',
    "client5": '/ip dhcp-client print count-only where interface=ether5 and comment=defconf and !disabled',
    "masq5": '/ip firewall nat print count-only where action=masquerade and chain=srcnat and out-interface=ether5 and comment="defconf: masquerade" and !disabled',
    "bridge5": "/interface bridge port print count-only where interface=ether5",
    "mesh5": "/interface mesh port print count-only where interface=ether5",
    "lan3": "/interface mesh port print count-only where mesh=field-l2 and interface=ether3 and !disabled",
    "lan4": "/interface mesh port print count-only where mesh=field-l2 and interface=ether4 and !disabled",
    "ap": "/interface mesh port print count-only where mesh=field-l2 and interface=field-ap and !disabled",
    "transit": "/interface ethernet print count-only where name=ether1 and running=yes",
    "link2": "/interface ethernet print count-only where name=ether2 and running=yes",
    "radio_port": "/interface mesh port print count-only where mesh=field-l2 and interface=fresh-wds02 and !disabled",
    "dynamic": "/interface mesh port print count-only where mesh=field-l2 and dynamic=yes and !disabled",
    "wds": "/interface wireless wds print count-only where running=yes",
    "active5": f'/interface mesh port print count-only where mesh=field-l2 and interface=ether5 and comment="{TAG}" and !disabled',
}


def probe():
    return "; ".join([query(), *MORE.values()])


def decode(lines):
    data = parse(lines[:len(CHECKS)])
    extra = lines[len(CHECKS):]
    if len(extra) != len(MORE) or any(not s.isascii() or not s.isdigit() for s in extra):
        raise ValueError("Неполные сведения об интерфейсах")
    data.update(zip(MORE, map(int, extra)))
    return data


def decide(pair, *, ready=False, stable_empty=False):
    if set(pair) != {1, 2}:
        return "stop_and_isolate"
    states = pair[1], pair[2]
    for s in states:
        if (set(s) != set(CHECKS) | set(MORE)
                or any(type(v) is not int or v < 0 for v in s.values())
                or any(s[k] != 1 for k in ("lan3", "lan4", "ap", "wds"))
                or s["bridge5"] or s["mesh5"] != s["active5"]
                or max(s["active5"], s["wan_link"]) > 1):
            return "stop_and_isolate"
    # Одна регистрация WDS не доказывает, что порт участвует в пересылке.
    a, b = states
    if a["transit"] != b["transit"] or a["transit"] not in (0, 1):
        return "stop_and_isolate"
    if a["link2"] or b["link2"] or a["dynamic"] or b["radio_port"]:
        return "stop_and_isolate"
    if a["radio_port"] != 1 - a["transit"] or b["dynamic"] != 1:
        return "stop_and_isolate"
    return next_action(links=tuple(bool(s["wan_link"]) for s in states),
                       isolated=tuple(not s["mesh5"] for s in states),
                       local_off=tuple(not any(s[k] for k in CHECKS if k != "wan_link")
                                       for s in states),
                       ready=ready, stable_empty=stable_empty, verified=True)


def prepare(node):
    return quiet(node) + [
        '/ip dhcp-client disable [find where interface=ether5 and comment=defconf]',
        '/ip firewall nat disable [find where action=masquerade and chain=srcnat and out-interface=ether5 and comment="defconf: masquerade"]',
    ]


def gate(node, owner):
    if node not in (1, 2) or owner not in (1, 2):
        raise ValueError("Неизвестная плата")
    if node != owner:
        return []
    return [f'/interface mesh port add mesh=field-l2 interface=ether5 path-cost=10 comment={TAG} disabled=no',
            f'/interface mesh port remove [find where mesh=field-l2 and interface=ether5 and comment="{TAG}"]']


def report(replies):
    """Проверка двух ответов probe без разрешения на открытие внешней сети."""
    if set(replies) != {1, 2}:
        raise ValueError("Нужны ответы обеих плат")
    pair = {n: decode(lines) for n, lines in replies.items()}
    action = decide(pair)
    return dict(observations=pair, action=action, apply=False)
