"""План прямой пары. Только чтение, без применения настроек."""
from ipaddress import IPv4Network

CHECKS = {
    "dhcp": ("/ip dhcp-server", "!disabled"),
    "watch": ("/system scheduler", 'name="fresh-watch02" and !disabled'),
    "job": ("/system script job", 'script="fresh-solo-check"'),
    "relay": ("/ip dhcp-relay", "!disabled"),
    "dhcp6": ("/ipv6 dhcp-server", "!disabled"),
    "ra": ("/ipv6 nd", "!disabled"),
    "gateway": ("/ip address", 'address="10.77.33.1/24" and !disabled'),
    "wan_client": ("/ip dhcp-client", "interface=ether5 and !disabled"),
    "wan_link": ("/interface ethernet", "name=ether5 and running=yes"),
    "nat": ("/ip firewall nat", "out-interface=ether5 and !disabled"),
    "dns": ("/ip dns", None),
}


def query():
    return "; ".join(f"{menu} print count-only where {condition}" if condition
                     else ":put [/ip dns get allow-remote-requests]"
                     for menu, condition in CHECKS.values())


def parse(lines):
    if len(lines) != len(CHECKS):
        raise ValueError("Неполный ответ RouterOS")
    result = {}
    for key, value in zip(CHECKS, lines):
        if key == "dns" and value in ("true", "false"):
            result[key] = int(value == "true")
        elif key != "dns" and value.isascii() and value.isdigit():
            result[key] = int(value)
        else:
            raise ValueError(f"Недостоверное значение {key}")
    return result


def plan(rows, uplink, network=None, observations=None):
    pair = [r["id"] for r in rows if r["id"] in (1, 2) and r["role"] == "mesh"]
    if sorted(pair) != [1, 2] or uplink not in pair:
        raise ValueError("Нужна прямая пара 01 и 02 с одним входом")
    blockers = ["Проверить отдельный защищённый доступ к управлению и откат",
                "Испытать с внешним DHCP на изолированном стенде"]
    if not network:
        blockers.append("Не задана IPv4-подсеть заказчика")
    elif IPv4Network(network).overlaps(IPv4Network("10.77.33.0/24")):
        blockers.append("Пересечение с адресами управления 10.77.33.0/24")
    nodes = {}
    for n in sorted(pair):
        state = (observations or {}).get(n, {})
        if set(state) != set(CHECKS) or any(type(v) is not int or v < 0 for v in state.values()):
            blockers.append(f"FIELD-{n:02} нет полной проверки состояния")
        else:
            blockers.extend(f"FIELD-{n:02} {k} = {v}" for k, v in state.items() if v)
        nodes[f"FIELD-{n:02}"] = dict(
            ether5="field-l2" if n == uplink else "disabled",
            clients=["ether3", "ether4", "fresh mesh"],
            transport=["ether1", "ether2", "WDS"],
            dhcp=False, fallback=False, relay=False, ra=False, dhcp6=False,
            wan_client=False, masquerade=False, dns_cache_for_clients=False)
    return dict(mode="transparent", apply=False, nodes=nodes, blockers=blockers,
                rollback="Сначала физически отключить внешний стык, затем вернуть профили обоих узлов")
