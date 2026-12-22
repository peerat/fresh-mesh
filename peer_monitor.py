"""Проверка регистрации соседей в журнале трёхузловой звезды."""
import argparse
import json
import math
from pathlib import Path
import re
from statistics import mean


def seconds(value):
    if not value or not re.fullmatch(r'(?:\d+h)?(?:\d+m)?(?:\d+s)?', value):
        raise ValueError('Неизвестная длительность регистрации')
    return sum(int(x) * {'s': 1, 'm': 60, 'h': 3600}[u]
               for x, u in re.findall(r'(\d+)([hms])', value))


def inspect(rows):
    events = []
    anomalies = []
    previous = {}
    last = None
    phases = []
    for t, active, nodes in rows:
        if not math.isfinite(t) or (last is not None and t < last):
            raise ValueError('Нарушен порядок опросов')
        if active not in (0, 1) or len(nodes) != 3:
            raise ValueError('Некорректный снимок')
        if [n[1] for n in nodes] != [active, active, 0]:
            anomalies.append(dict(at=t, expected=active, registrations=[n[1] for n in nodes]))
        if [set(n[2]) for n in nodes] != [{'2', '3'}, {'1'}, {'1'}]:
            anomalies.append(dict(at=t, peers=[sorted(n[2]) for n in nodes]))
        if not phases or active != phases[-1]['active']:
            phases.append(dict(active=active, start=t, duration=0, max_gap=0,
                               cpu=[[], [], []], samples=0))
        phase = phases[-1]
        if phase['samples']:
            phase['max_gap'] = max(phase['max_gap'], t - last)
        phase['samples'] += 1
        phase['duration'] = t - phase['start']
        for i, (cpu, _, peers) in enumerate(nodes, 1):
            if not 0 <= cpu <= 100:
                raise ValueError('Неверная загрузка CPU')
            phase['cpu'][i-1].append(cpu)
            for peer, stats in peers.items():
                key = f'{i}-{peer}'
                age = seconds(stats['uptime'])
                if key in previous and age < previous[key]:
                    events.append(dict(at=t, port=key, before=previous[key], after=age))
                previous[key] = age
        last = t
    if not phases:
        raise ValueError('Нет наблюдений')
    for phase in phases:
        phase['cpu'] = [dict(avg=round(mean(data), 1), peak=max(data)) for data in phase['cpu']]
    return dict(phases=phases, uptime_drops=events, anomalies=anomalies)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('log', type=Path)
    args = parser.parse_args()
    try:
        with args.log.open() as stream:
            print(json.dumps(inspect(json.loads(line) for line in stream), indent=2))
    except (OSError, TypeError, KeyError, IndexError, ValueError) as exc:
        parser.error(str(exc))
