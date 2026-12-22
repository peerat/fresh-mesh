"""Офлайн-план дерева fresh mesh с фиксированным ядром 01–02.

Номер в unavailable выключает узел, пара номеров выключает одно ребро
в обе стороны. Сохранённый локальный линк с родителем предпочтительнее
резерва, даже если родитель потерял путь к ядру. При переключении старое
ребро должно быть закрыто до открытия нового. Убывание ID на каждом шаге
к родителю и единственность родителя исключают циклы при любых отказах.
"""


def _profiles(rows):
    if not isinstance(rows, list):
        raise ValueError("Нужен массив inventory")
    profiles = {}
    for row in rows:
        if not isinstance(row, dict) or row.get("role") != "mesh":
            raise ValueError("Нужен профиль mesh")
        node = row.get("id")
        if type(node) is not int or not 1 <= node <= 89 or node in profiles:
            raise ValueError("Недопустимый или повторный ID")
        primary = row.get("primary", None if node == 1 else 1)
        backup = row.get("backup", 2 if node == 3 else None)
        profiles[node] = (primary, backup)
    if not {1, 2} <= profiles.keys():
        raise ValueError("Нужно ядро 01 и 02")
    for node, (primary, backup) in profiles.items():
        if node <= 2 and (primary, backup) != ((None, None) if node == 1 else (1, None)):
            raise ValueError("Связь ядра фиксирована")
        if node > 1 and primary is None:
            raise ValueError("Нет основного родителя")
        for parent in (primary, backup):
            if parent is not None and (type(parent) is not int or parent not in profiles or parent >= node):
                raise ValueError("Родитель должен иметь существующий меньший ID")
        if backup is not None and backup == primary:
            raise ValueError("Резерв совпадает с основным родителем")
    return profiles


def plan(rows, unavailable=()):
    """Возвращает лес доступных узлов, без команд управления и разрешений DHCP."""
    profiles = _profiles(rows)
    offline, broken = set(), set()
    if isinstance(unavailable, (str, bytes, dict)):
        raise ValueError("Нужна последовательность отказов")
    try:
        failures = iter(unavailable)
    except TypeError:
        raise ValueError("Нужна последовательность отказов") from None
    for item in failures:
        if type(item) is int and item in profiles:
            offline.add(item)
        elif (isinstance(item, (list, tuple)) and len(item) == 2
              and all(type(n) is int and n in profiles for n in item)):
            parent, node = sorted(item)
            if parent not in profiles[node]:
                raise ValueError("Такое ребро не задано")
            broken.add((node, parent))
        else:
            raise ValueError("Неизвестный узел или некорректный отказ")

    parents, roots, groups = {}, {}, {}
    for node in sorted(profiles.keys() - offline):
        parent = next((p for p in profiles[node] if p in roots and (node, p) not in broken), None)
        parents[node] = parent
        roots[node] = roots[parent] if parent is not None else node
        groups.setdefault(roots[node], []).append(node)

    return {
        "parents": parents,
        "components": list(groups.values()),
        "dhcp_candidate": 1 if parents.get(2) == 1 else None,
        "limits": [
            "Только модель, радиодоступность и пропускная способность не проверены.",
            "На узле допускается одно активное соединение с родителем.",
            "Для DHCP на 01 нужны подтверждённая связь ядра и свободные ETH5 всей компоненты.",
        ],
    }
