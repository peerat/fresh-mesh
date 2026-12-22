"""Произвольная радиовидимость. Без подключения и записи на платы."""

import fleet
import mesh_status
from peer_tree import converge


def calculate(nodes, sightings, down=(), losses=(), *, directional=False):
    """Пара принимается только при двух подтверждениях в одном свежем кадре."""
    if not isinstance(sightings, list):
        raise ValueError('Ожидается список направленных наблюдений')
    converge(nodes, [])
    dead = set()
    for n in down:
        if type(n) is not int or n not in nodes or n in dead:
            raise ValueError('Неизвестный или повторно отключённый узел')
        dead.add(n)
    seen = {}
    for item in sightings:
        if not isinstance(item, (list, tuple)) or len(item) != 3:
            raise ValueError('Нужны наблюдатель, сосед, метрика')
        a,b,cost = item
        if (any(type(n) is not int or n not in nodes for n in (a,b)) or a == b
                or type(cost) is not int or not 1 <= cost <= 200000000 or (a,b) in seen):
            raise ValueError('Неизвестный сосед, повтор или ошибочная метрика')
        seen[a,b] = cost
    blocked = set()
    for a,b in losses:
        if (type(a) is not int or type(b) is not int or
                ((a,b) not in seen and (b,a) not in seen)):
            raise ValueError('Неизвестная линия')
        blocked.update(((a,b),(b,a)))
    edges, single = [], []
    live = {n:v for n,v in nodes.items() if n not in dead}
    for a,b in sorted(seen):
        if a not in live or b not in live or (a,b) in blocked:
            continue
        if (b,a) not in seen:
            single.append((a,b))
        elif a < b:
            edges.append((a,b,seen[a,b],seen[b,a]) if directional else (a,b,max(seen[a,b],seen[b,a])))
    if not live:
        return dict(components=[],forwarding=[],alternate=[],one_way=[],roots={},
                    costs={},parents={},rounds=0,offline=sorted(dead))
    result = converge(live,edges,directional=directional)
    groups = {}
    for n,root in result['roots'].items():
        groups.setdefault(root,[]).append(n)
    result.update(components=list(groups.values()), one_way=single, offline=sorted(dead))
    return result


def simulate(data):
    if not isinstance(data,dict) or set(data) not in ({'bridges','frames'}, {'bridges','frames','directional'}):
        raise ValueError('Ожидаются bridges и frames')
    directional = data.get('directional', False)
    if type(directional) is not bool:
        raise ValueError('directional должен быть логическим значением')
    ids = data['bridges']
    if (not isinstance(ids,list) or not ids or not isinstance(data['frames'],list)
            or not data['frames'] or any(not isinstance(p,list) or len(p)!=2 for p in ids)):
        raise ValueError('Неверная структура сценария')
    nodes = dict(ids)
    if len(nodes)!=len(ids) or any(type(bid) is not int or not 0 < bid < 2**64 for _,bid in ids):
        raise ValueError('Проверьте идентификаторы')
    results = []
    for frame in data['frames']:
        if not isinstance(frame,dict) or not set(frame) <= {'seen','down','loss'}:
            raise ValueError('Неверный кадр')
        # Не переносим отсутствующие наблюдения между кадрами.
        results.append(calculate(nodes,frame['seen'],frame.get('down',()),frame.get('loss',()), directional=directional))
    return dict(model=True, apply=False, frames=results)


def observed(base, rows, replies, down=(), losses=()):
    """Существующие регистрации WDS — нижняя граница потенциальной видимости."""
    allowed = {r['id'] for r in rows if r['role']=='mesh' and not r.get('staged')}
    owners, samples, nodes = {}, {}, {}
    for lines in replies:
        n,serial,mac,_,peers = mesh_status.decode(lines)
        if (n not in allowed or n in samples or mac in owners or len(set(peers)) != len(peers)
                or not fleet.registry(base,rows,serial,n)):
            raise ValueError('Не подтверждён состав')
        owners[mac] = n
        samples[n] = peers
        # В черновике у всех мостов одинаковый приоритет. Для прогноза используем
        # MAC wlan1 как воспроизводимый порядок, реальный Bridge ID нужно измерить.
        nodes[n] = int(mac.replace(':',''),16)
    seen = []
    unknown = {}
    for n,addresses in samples.items():
        for address in addresses:
            if address not in owners:
                unknown[n] = unknown.get(n,0)+1
            else:
                seen.append((n,owners[address],100))
    result = calculate(nodes,seen,down,losses)
    result.update(model=True, apply=False, missing=sorted(allowed - samples.keys()),
                  unknown=unknown, source='registered-wds-only')
    return result
