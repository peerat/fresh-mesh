"""Задержка контрольных ICMP с ноутбука. Один срок для всех темпов."""
import json
import math
from statistics import median

DEADLINE = 1000
NODES = ('01', '02', '03')
ORDER = 'ABCCBA'


def metrics(times):
    valid = []
    maximum = run = late = 0
    for t in times:
        if t is not None and (type(t) not in (int, float) or not math.isfinite(t) or t < 0):
            raise ValueError('Некорректная задержка')
        if t is None or t > DEADLINE:
            run += 1
            maximum = max(run, maximum)
        else:
            run = 0
            late += int(t > 50)
            valid.append(t)
    valid.sort()

    def percentile(q):
        return valid[math.ceil(q*len(valid))-1] if valid else None

    return dict(sent=len(times), missed=len(times)-len(valid), late=late,
                longest=maximum, p50=percentile(.5), p95=percentile(.95),
                p99=percentile(.99), maximum=max(valid, default=None))


def window(data, label):
    interval, count = (.2,150) if label == 'C' else (.05,600)
    if label == 'P':
        count = 400
    tx, rx = data['tx'], data['rx']
    if (label not in ('A','B','C','P') or data['interval'] != interval or len(tx) != count
            or len(rx) != 3 or any(len(row) != count for row in rx)
            or any(len(row) != 3 for row in tx)):
        raise ValueError('Окно неполное или изменён интервал')
    offsets = []
    for i,row in enumerate(tx):
        for j,t in enumerate(row):
            if not math.isfinite(t) or t < 0 or (i and t <= tx[i-1][j]):
                raise ValueError('Нарушен порядок отправки')
            offsets.append(abs(t-i*interval))
    cpu = data['cpu']
    if label == 'P':
        if not cpu or any(len(r) != 2 or r[0] != cpu[0][0] or r[0] not in (1,3)
                          or type(r[1]) is not int or not 0 <= r[1] <= 100 for r in cpu):
            raise ValueError('Изменился опрашиваемый узел')
    elif (bool(cpu) != (label == 'B') or
            any(len(row) != 3 or any(type(c) is not int or not 0 <= c <= 100 for c in row)
                for row in cpu)):
        raise ValueError('Нет подтверждения режима опроса')
    results = {name:metrics(times) for name,times in zip(NODES,rx)}
    only_radio = sum(all(t is not None and t <= 50 for t in (a,b)) and
                     (c is None or c > 50) for a,b,c in zip(*rx))
    return dict(nodes=results, radio_only_over_50_or_missing=only_radio,
                max_schedule_error_ms=round(1000*max(offsets),3),
                cpu01_median=median(r[0] for r in cpu) if label == 'B' else None,
                poll_node=cpu[0][0] if label == 'P' else None,
                poll_cpu_median=median(r[1] for r in cpu) if label == 'P' else None)


def review(folder):
    windows = {}
    groups = {}

    def collect(name, key, data):
        windows[name] = window(data, name[0])
        group = groups.setdefault(key, [[] for _ in NODES])
        for target, series in zip(group, data['rx']):
            target.extend(series)

    for i,label in enumerate(ORDER):
        name = label+str(i)
        data = json.loads((folder/(name+'.json')).read_text())
        collect(name, label, data)
    if any(folder.glob('P[0-3].json')):
        for i,node in enumerate((1,3,3,1)):
            name = 'P'+str(i)
            data = json.loads((folder/(name+'.json')).read_text())
            collect(name, f'poll-{node:02}', data)
            if windows[name]['poll_node'] != node:
                raise ValueError('Нарушена последовательность опросов')
    summary = {}
    for group, rows in groups.items():
        summary[group] = {}
        for node, times in zip(NODES, rows):
            result = metrics(times)
            # Границы раздельных окон не являются непрерывной серией.
            del result['longest']
            result['late_pct'] = round(100*result['late']/result['sent'], 2)
            summary[group][node] = result
    return dict(deadline_ms=DEADLINE, groups=summary, windows=windows, applied=False)
