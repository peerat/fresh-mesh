"""Сопоставление мощности, уровня приёма и доставки в одной фазе опыта A–B–A."""
import argparse
import json
import math
from pathlib import Path

from peer_window import window
from radio_samples import report


def interval(rows, start, end, mode, *, frequency=2462):
    if not math.isfinite(start) or not math.isfinite(end) or end <= start:
        raise ValueError('Неверное окно измерения')
    selected = []
    for t, duration, nodes in rows:
        if t < start or t + duration > end:
            continue
        if duration < 0 or not math.isfinite(t + duration):
            raise ValueError('Неверная метка опроса')
        for node in nodes:
            if 'error' in node:
                continue
            if node['mode'] != mode or node['production'] != 0:
                raise ValueError('Внутри фазы изменился режим или появился штатный WDS')
            if not node['channel'].startswith(f'{frequency}/20/'):
                raise ValueError('Не подтверждён канал стенда')
        selected.append([t, duration, nodes])
    result = report(selected)
    result['start_gap'] = round(selected[0][0] - start, 2)
    result['end_gap'] = round(end - selected[-1][0], 2)
    return result


def phase(folder, label, count, start, end):
    if label not in ('A', 'B', 'C') or count < 1:
        raise ValueError('Требуется фаза A, B или C и число серий')
    mode = 'all-rates-fixed' if label == 'B' else 'default'
    for n in (1, 2, 3):
        values = (folder / f'{label}-{n}.txt').read_text().splitlines()
        if len(values) < 2 or values[0] != mode or (label == 'B' and values[1] != '5'):
            raise ValueError(f'Не подтверждена мощность на узле {n}')
    with (folder / 'radio.jsonl').open() as stream:
        radio = interval((json.loads(line) for line in stream), start, end, mode)
    ping = window(folder, [f'star{label}{i+1}' for i in range(count)])
    return dict(label=label, seconds=round(end-start, 2), radio=radio, ping=ping)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('manifest', type=Path)
    args = parser.parse_args()
    try:
        data = json.loads(args.manifest.read_text())
        for row in data:
            print(json.dumps(phase(args.folder, **row)))
    except (OSError, ValueError, TypeError, KeyError, IndexError) as exc:
        parser.error(str(exc))
