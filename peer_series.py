"""Сравнение парных ICMP-серий стенда с корнем 01 с резервом 02–03 или без него."""
import argparse
from pathlib import Path
import re

from peer_check import triangle, check
from peer_loss import measure


def direction(raw, target):
    result = measure(raw)
    for line in raw.splitlines():
        fields = line.split()
        if len(fields) < 2 or not fields[0].isdigit():
            continue
        if (fields[1] != f'198.18.0.{target}' or
                (fields[2:] != ['timeout'] and
                 (len(fields) != 5 or fields[2] != '1400'))):
            raise ValueError('Не совпали адрес, размер или тип ответа')
    if result['sent'] != 40:
        raise ValueError('Ожидается 40 запросов на направление')
    return result['received']


def star_snapshot(folder):
    links = [(1, 2), (1, 3)]
    expected = {f'{i}-{j}.txt' for a, b in links for i, j in ((a, b), (b, a))}
    actual = {p.name for p in folder.glob('*.txt') if re.fullmatch(r'\d+-\d+\.txt', p.name)}
    if actual != expected:
        raise ValueError('Ожидаются только линии 01–02 и 01–03')
    return check({i: (folder / f'bridge-{i}.txt').read_text() for i in (1, 2, 3)},
                 {(i, j): (folder / f'{i}-{j}.txt').read_text()
                  for a, b in links for i, j in ((a, b), (b, a))}, links)


def series(folder, label):
    if not re.fullmatch(r'(auto|fixed|star)[A-Za-z0-9]+', label):
        raise ValueError('Имя серии должно начинаться с fixed, auto или star')
    for suffix in ('pre', 'post'):
        path = folder / (label + suffix)
        star = label.startswith('star')
        tree = star_snapshot(path) if star else triangle(path, adaptive=label.startswith('auto'))
        if tree['roots'][1] != 1 or tree['alternate'] != ([] if star else [(2, 3)]):
            raise ValueError('Требуется путь 02–01–03 с корнем 01')
    scores = {}
    for a, b in ((1, 2), (1, 3), (2, 3)):
        path = folder / f'{label}_{a}{b}'
        scores[a, b] = tuple(direction((path / f'{i}-{j}.ping').read_text(), j)
                             for i, j in ((a, b), (b, a)))
    return scores


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('labels', nargs='+')
    args = parser.parse_args()
    for name in args.labels:
        try:
            scores = series(args.folder, name)
        except (ValueError, OSError) as exc:
            parser.error(f'{name} {exc}')
        print(name, *(f'{a}↔{b} {sum(v)}/80 ({v[0]}+{v[1]})'
                      for (a, b), v in scores.items()))
