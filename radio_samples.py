"""Сводка пассивных опросов wlan1 для звезды 01–02, 01–03."""
import argparse
import json
from pathlib import Path
from statistics import median

from peer_monitor import seconds


def stats(values):
    if not values:
        return None
    return dict(count=len(values), low=min(values), median=median(values), high=max(values))


def report(rows):
    if not rows or any(len(r[2]) != 3 for r in rows):
        raise ValueError('Ожидаются снимки трёх узлов')
    gaps = [b[0]-a[0] for a, b in zip(rows, rows[1:])]
    if gaps and min(gaps) < 0:
        raise ValueError('Нарушен порядок опросов')
    result = dict(count=len(rows), duration=round(rows[-1][0]-rows[0][0], 2),
                  max_gap=round(max(gaps, default=0), 2), nodes={}, links={})
    for i, peers in enumerate([('2','3'), ('1',), ('1',)], 1):
        data = [r[2][i-1] for r in rows if 'error' not in r[2][i-1]]
        result['nodes'][i] = dict(errors=len(rows)-len(data),
                                  cpu=stats([n['cpu'] for n in data]),
                                  noise=stats([n['noise'] for n in data]),
                                  channels=sorted({n['channel'] for n in data}))
        for peer in peers:
            samples = [n['peers'][peer] for n in data if peer in n['peers']]
            ages = [seconds(p['uptime']) for p in samples]
            metrics = dict(missing=len(data)-len(samples),
                           uptime_drops=sum(a>b for a,b in zip(ages,ages[1:])))
            for key, unit in [('signal-strength','dBm'), ('tx-ccq','%'),
                              ('signal-to-noise','dB'), ('tx-frames-timed-out','')]:
                metrics[key] = stats([int(p[key].removesuffix(unit)) for p in samples if key in p])
            result['links'][f'{i}-{peer}'] = metrics
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('log', type=Path)
    args = parser.parse_args()
    try:
        with args.log.open() as stream:
            print(json.dumps(report([json.loads(line) for line in stream]), indent=2))
    except (OSError, TypeError, KeyError, IndexError, ValueError) as exc:
        parser.error(str(exc))
