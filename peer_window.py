"""Сводка независимых двусторонних серий с проверкой пути до и после."""
import argparse
import json
import re
from math import ceil
from pathlib import Path

from peer_loss import measure
from peer_series import series


def rtt_us(value):
    if not re.fullmatch(r'(?:\d+s)?(?:\d+ms)?(?:\d+us)?', value) or not value:
        raise ValueError('Неизвестная запись RTT')
    return sum(int(n) * {'s': 1000000, 'ms': 1000, 'us': 1}[unit]
               for n, unit in re.findall(r'(\d+)(ms|us|s)', value))


def summarize(raws):
    times = []
    sent = received = longest = 0
    for raw in raws:
        result = measure(raw)
        sent += result['sent']
        received += result['received']
        longest = max(longest, result['longest'])
        for row in raw.splitlines():
            fields = row.split()
            if len(fields) == 5 and fields[0].isdigit():
                times.append(rtt_us(fields[4]))
    if not sent or len(times) != received:
        raise ValueError('Нет данных или не совпадает число ответов')
    return dict(sent=sent, received=received, longest=longest,
                p95_ms=sorted(times)[ceil(0.95 * received)-1] / 1000 if times else None)


def window(folder, labels):
    if not labels or len(set(labels)) != len(labels):
        raise ValueError('Нужны неповторяющиеся серии')
    profiles = {re.match(r'auto|fixed|star', label)[0] for label in labels
                if re.match(r'auto|fixed|star', label)}
    if len(profiles) != 1:
        raise ValueError('Выберите один профиль')
    groups = {}
    for label in labels:
        for a, b in series(folder, label):
            path = folder / f'{label}_{a}{b}'
            for i, j in ((a, b), (b, a)):
                name = f'{i}-{j}'
                groups.setdefault(name, []).append((path / f'{name}.ping').read_text())
    return {name: summarize(raws) for name, raws in groups.items()}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('labels', nargs='+')
    args = parser.parse_args()
    try:
        print(json.dumps(window(args.folder, args.labels), indent=2))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
