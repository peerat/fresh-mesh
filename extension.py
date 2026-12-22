"""Радиоветвь нового узла. Только дельта для локального черновика, без импорта.

До сборки сверить свободные имена и метки, отсутствие старых разрешений,
общие параметры защищённого wlan1, field-l2 и отсутствие прочих путей в L2.
У static-mesh wds-default-bridge=none, у dynamic-mesh он равен field-l2.
Добавление допускается один раз после сравнения со свежими снимками.
"""
import re

import radio_reserve


def _valid_id(n):
    return type(n) is int and 1 <= n <= 89


def _macs(macs, required):
    if not isinstance(macs, dict) or not required.issubset(macs):
        raise ValueError("Нужны MAC wlan1 всех участников ветви")
    result = {}
    for n, address in macs.items():
        if (not _valid_id(n) or not isinstance(address, str)
                or not re.fullmatch(r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}", address)
                or int(address[:2], 16) & 1 or address == "00:00:00:00:00:00"):
            raise ValueError("Проверь ID и индивидуальный MAC wlan1")
        result[n] = address.upper()
    if len(set(result.values())) != len(result):
        raise ValueError("Повтор MAC wlan1")
    return result


def _link(local, peer, address, dynamic, alternate, standby):
    tag = f"FIELD-{local:02}"
    lines = [
        f"/interface wireless access-list add interface=wlan1 mac-address={address} "
        f"authentication=yes forwarding=no comment={tag}-transport-access-{peer:02}",
        f"/interface wireless connect-list add interface=wlan1 mac-address={address} "
        f"connect=yes security-profile=field-transit comment={tag}-transport-connect-{peer:02}",
    ]
    if local not in dynamic:
        name = f"fresh-wds{peer:02}"
        role = "triangle" if alternate else "star"
        lines += [
            f"/interface wireless wds add name={name} master-interface=wlan1 "
            f"wds-address={address} disabled={'yes' if standby else 'no'}",
            f"/interface mesh port add interface={name} mesh=field-l2 path-cost=100 "
            f"disabled=no comment={tag}-{role}-{peer:02}",
        ]
    return lines


def _reserve(node, primary, backup):
    # Подстановка в один проход. ID могут совпадать с 01, 02, 03
    # в произвольном порядке, например основной 02 и резервный 01.
    mapping = {
        "FIELD-03-star-01": f"FIELD-{node:02}-star-{primary:02}",
        "FIELD-03-triangle-02": f"FIELD-{node:02}-triangle-{backup:02}",
        "fresh-wds01": f"fresh-wds{primary:02}",
        "fresh-wds02": f"fresh-wds{backup:02}",
        "FM03": f"FM{node:02}",
        radio_reserve.NAME: f"fresh-radio{node:02}",
        radio_reserve.TAG: f"FM-radio{node:02}-v1",
    }
    pattern = re.compile("|".join(map(re.escape, mapping)))
    template = radio_reserve.install()
    if any(key not in template[0] for key in mapping):
        raise ValueError("Изменился шаблон радиорезерва, нужна повторная проверка")
    return [pattern.sub(lambda match: mapping[match[0]], line) for line in template]


def render(node, primary, backup, macs, dynamic):
    """Вернуть команды по платам. Сначала родители, затем новый узел."""
    if not _valid_id(node) or node < 4:
        raise ValueError("Для расширения нужен ID 4–89")
    parents = [primary] if backup is None else [primary, backup]
    if any(not _valid_id(p) or p >= node for p in parents) or primary == backup:
        raise ValueError("Нужны разные родители с меньшими ID")
    if (not isinstance(dynamic, (set, frozenset)) or any(not _valid_id(i) for i in dynamic)
            or node in dynamic):
        raise ValueError("Новый узел требует static-mesh, проверь набор dynamic-mesh")
    addresses = _macs(macs, {node, *parents})
    result = {}
    branch = []
    for parent in parents:
        alternate = parent == backup
        result[parent] = _link(parent, node, addresses[node], dynamic, alternate, False)
        branch.extend(_link(node, parent, addresses[parent], dynamic, alternate, alternate))
    if backup is not None:
        branch.extend(_reserve(node, primary, backup))
    result[node] = branch
    return result
