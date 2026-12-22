"""Профили и недоверенные данные RouterOS. Никакого исполнения ввода."""
import ipaddress
import re
import shlex
import sqlite3
from decimal import Decimal
from reader import private_dir, SECTIONS

PROFILES = {
    "RB951Ui-2HnD": ({"951Ui-2HnD", "RB951Ui-2HnD"}, "mipsbe", 1, "ether5"),
    "RBD52G-5HacD2HnD-TC": ({"hAP ac^2", "hAP ac²", "hAP ac2", "D52G-5HacD2HnD",
                             "RBD52G-5HacD2HnD-TC", "RBD52G-5HacD2HnD"}, "arm", 2, None),
    "RB951G-2HnD": ({"951G-2HnD", "RB951G-2HnD"}, "mipsbe", 1, None),
}
LAN = ipaddress.ip_network("10.77.33.0/24")


def registry(base, rows, serial, node, reserve=False):
    """Одна транзакция на плату, без автоматического перевыделения."""
    path = private_dir(base) / "boards.sqlite"
    if path.is_symlink():
        raise ValueError("Ссылка вместо реестра")
    if not reserve and not path.exists():
        return False
    db = sqlite3.connect(path.as_uri() + ("?mode=rwc" if reserve else "?mode=ro"), uri=True)
    try:
        with db:
            if reserve:
                db.execute("BEGIN IMMEDIATE")
                db.execute("CREATE TABLE IF NOT EXISTS boards(serial TEXT PRIMARY KEY, id INTEGER UNIQUE, model TEXT)")
            known = {r["id"]: r["model"] for r in rows}
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='expansion'").fetchone():
                for s, n, model in db.execute("SELECT serial,id,model FROM expansion WHERE id=? OR serial=?", (node, serial)):
                    if (s, n, model) != (serial, node, known.get(node)):
                        raise ValueError("Конфликт планового ID и платы")
            found = False
            for s, n, model in db.execute("SELECT serial,id,model FROM boards"):
                if known.get(n) != model or (s == serial) != (n == node):
                    raise ValueError("Конфликт реестра, ID или замена платы")
                found |= s == serial
            if reserve and not found:
                db.execute("INSERT INTO boards VALUES (?,?,?)", (serial, node, known[node]))
            return found or reserve
    finally:
        db.close()


def parse(data):
    parts = re.split(r"(?m)^===([a-z0-9]+)===[ \t]*$", data.replace("\r", ""))
    names = parts[1::2]
    if (names != [*SECTIONS, "end"]
            or parts[0].strip() or parts[-1].strip()):
        raise ValueError("Неполный или неоднозначный снимок")
    result = {}
    for name, block in zip(names, parts[2::2]):
        if name in ("resource", "routerboard"):
            values = {}
            for line in block.splitlines():
                key, sep, value = line.strip().partition(":")
                if sep:
                    if key in values:
                        raise ValueError("Повтор поля снимка")
                    values[key] = value.strip()
            result[name] = values
        elif name != "end":
            records = []
            for line in block.splitlines():
                line = line.strip()
                if not line or line.startswith(("Flags:", "Columns:", ";;;")):
                    continue
                record = {}
                flags = ""
                tokens = shlex.split(line)
                # RouterOS 7.18 print terse leaves comments unquoted, including
                # text like "drop hop-limit=1". The firewall record starts at chain=.
                if name in ("filters", "ipv6filters", "nat"):
                    start = next((i for i, t in enumerate(tokens) if "=" in t), None)
                    chains = [i for i, t in enumerate(tokens) if t.startswith("chain=")]
                    if start is not None and tokens[start].startswith("comment=") and chains:
                        if len(chains) != 1:
                            raise ValueError("Неоднозначная цепочка firewall")
                        tokens[start:chains[0]] = [" ".join(tokens[start:chains[0]])]
                for token in tokens:
                    if "=" in token:
                        key, value = token.split("=", 1)
                        if key in record or key == "_flags":
                            raise ValueError("Повтор атрибута")
                        record[key] = value
                    elif not record and token.isalpha():
                        flags += token
                if not record:
                    raise ValueError("Нужен вывод print terse")
                record["_flags"] = flags
                records.append(record)
            result[name] = records
    serial = result["routerboard"]["serial-number"].upper()
    if not re.fullmatch("[A-Z0-9]{4,32}", serial):
        raise ValueError("Проверь идентификатор платы")
    result["serial"] = serial
    return result


def size(value):
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([KMGT]?)(i?)B", value, re.I)
    if not match:
        raise ValueError("Неизвестная единица памяти")
    number, unit, binary = match.groups()
    return int(Decimal(number) * (1024 if binary else 1000) ** " KMGT".index(unit.upper()))


def matches(row, s):
    aliases, arch, _, _ = PROFILES.get(row["model"], (set(), "", 0, None))
    resource = s["resource"]
    return (row["role"] == "mesh" and s["routerboard"].get("model") in aliases
            and resource.get("board-name") in aliases and resource.get("architecture-name") == arch)


def inspect(row, s, cable):
    errors = []
    def require(ok, message):
        if not ok:
            errors.append(message)

    resource = s["resource"]
    _, _, radios, poe = PROFILES.get(row["model"], (set(), "", 0, None))
    require(matches(row, s), "Плата или архитектура вне профиля")
    version = resource["version"].split()[0]
    require(re.fullmatch(r"7\.\d+(?:\.\d+)?", version), "Нужна проверка версии RouterOS 7")
    for key, minimum in (("free-hdd-space", 2), ("free-memory", 8)):
        require(size(resource[key]) >= minimum * 2**20, "Мало " + key)
    packages = [p for p in s["packages"] if "X" not in p["_flags"] and p.get("disabled") != "yes"]
    for name in ("routeros", "wireless"):
        require([p.get("version") for p in packages if p["name"] == name] == [version],
                "Проверь пакет " + name)
    require(not any(p["name"].startswith(("wifi-qcom", "wifiwave2")) for p in packages),
            "Иной стек Wi-Fi, рассмотреть проводную AP")
    interfaces = {p["name"]: p for p in s["interfaces"]}
    require(len(interfaces) == len(s["interfaces"]), "Дубли интерфейсов")
    physical = {p["name"]: p for p in s["ethernet"]}
    require(len(physical) == len(s["ethernet"]) == 5, "Проверь число Ethernet")
    for i in range(1, 6):
        port = f"ether{i}"
        require(port in physical and physical[port].get("default-name") == port
                and interfaces.get(port, {}).get("type") == "ether", "Сверь " + port)
    for i in range(1, radios + 1):
        require(interfaces.get(f"wlan{i}", {}).get("type") == "wlan", "Сверь радиоинтерфейс")
    require(cable in ("ether3", "ether4") and "R" in interfaces.get(cable, {}).get("_flags", ""),
            "Проверь кабель управления")
    if poe:
        require(physical.get(poe, {}).get("poe-out") == "off", "PoE OUT не подтверждён off")
    for item in s["ports"]:
        require(item["interface"] not in physical and not item["interface"].startswith("wlan"),
                "Порт занят bridge, нужна миграция")
    seen = set()
    for item in s["addresses"]:
        addr = ipaddress.ip_interface(item["address"])
        require(addr.ip not in seen, "Дубль адреса")
        seen.add(addr.ip)
        if addr.network.overlaps(LAN):
            require(str(addr) == f'10.77.33.{10+row["id"]}/24' and item["interface"] == "field-l2",
                    "Пересечение адреса fresh mesh, включая WAN")
    for item in s["leases"]:
        require(ipaddress.ip_address(item["address"]) not in LAN, "Учесть аренды fresh mesh")
    for pool in s["pools"]:
        for pair in pool["ranges"].split(","):
            ends = [ipaddress.IPv4Address(x) for x in pair.split("-")]
            require(len(ends) <= 2 and ends[0] <= ends[-1] and
                    (ends[-1] < LAN.network_address or ends[0] > LAN.broadcast_address),
                    "Пересечение или ошибка пула")
    enabled_servers = [d for d in s["servers"] if "X" not in d["_flags"] and d.get("disabled") != "yes"]
    require(not enabled_servers, "Существующий DHCP, исключить второй сервер")
    require(not s["clients"] or [p["interface"] for p in s["clients"]] == ["ether5"],
            "Проверить DHCP-клиенты и маршруты")
    require(not any(s[k] for k in ("filters", "nat", "ipv6filters")), "Проверить порядок firewall и NAT")
    return sorted(set(errors))


def crosscheck(rows, devices):
    expected = {r["id"]: r for r in rows if r["role"] == "mesh"}
    errors = set()
    owners = {}
    pools = []

    def unique(kind, value, node):
        previous = owners.setdefault((kind, value), node)
        if previous != node:
            errors.add(f"FIELD-{previous:02} / FIELD-{node:02} — повтор {kind}")

    for n in expected.keys() - devices.keys():
        errors.add(f"FIELD-{n:02} — нет снимка")
    for n, (s, cable) in devices.items():
        row = expected[n]
        errors.update(f"FIELD-{n:02} — {issue}" for issue in inspect(row, s, cable))
        unique("платы", s["serial"], n)
        for item in s["addresses"]:
            if item["interface"] != "ether5":
                unique("IP", ipaddress.ip_interface(item["address"]).ip, n)
        for item in s["leases"]:
            unique("IP", ipaddress.ip_address(item["address"]), n)
        for item in s["pools"]:
            for span in item["ranges"].split(","):
                ends = [ipaddress.IPv4Address(x) for x in span.split("-")]
                for a, b, owner in pools:
                    if a <= ends[-1] and ends[0] <= b:
                        errors.add(f"FIELD-{owner:02} / FIELD-{n:02} — пересечение пулов")
                pools.append((ends[0], ends[-1], n))
    return sorted(errors)
