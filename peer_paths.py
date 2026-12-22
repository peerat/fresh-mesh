"""Сравнение всех направлений в треугольнике при смене корневого моста."""
import argparse
import itertools
import re
from pathlib import Path

import peer_check
import peer_loss


def phase(folder, pairs=None):
    before = peer_check.triangle(folder)
    end = folder.with_name(folder.name + '-end')
    after = peer_check.triangle(end)
    if before != after:
        raise ValueError('Изменилось дерево между снимками.')
    identities = {}
    for n in (1, 2, 3):
        name = f'bridge-{n}.txt'
        ids = [peer_check.fields_from((d / name).read_text())['bridge-id'] for d in (folder, end)]
        if ids[0] != ids[1]:
            raise ValueError('Изменился Bridge ID во время серии.')
        identities[n] = ids[0].split('.')[1].upper()
    root = before['roots'][1]
    samples = {}
    for a, b in (itertools.permutations((1, 2, 3), 2) if pairs is None else pairs):
        ports = [peer_check.fields_from((d / f'{a}-{b}.txt').read_text()) for d in (folder, end)]
        for field in ('interface', 'port-id', 'discard-transitions', 'forward-transitions', 'topology-changes'):
            if not ports[0].get(field) or ports[0][field] != ports[1].get(field):
                raise ValueError(f'Порт {a} к {b}, отсутствует или изменилось поле {field}.')
        raw = (folder / f'{a}-{b}.ping').read_text()
        result = peer_loss.measure(raw)
        for row in raw.splitlines():
            if re.match(r'^\s*\d+\s+\S', row):
                fields = row.split()
                if fields[1] != f'198.18.0.{b}' or fields[2] not in ('1400', 'timeout'):
                    raise ValueError('Не совпадает адрес назначения или размер.')
        samples[a,b] = result
    return identities, root, samples


def compare(folders):
    first = None
    count = None
    roots = set()
    rows = []
    for folder in folders:
        ids, root, samples = phase(folder)
        if first is None:
            first = ids
        if ids != first:
            raise ValueError('Сменился состав мостов.')
        roots.add(root)
        for (a,b), result in samples.items():
            if count is None:
                count = result['sent']
            if result['sent'] != count:
                raise ValueError('Серии различаются по длине.')
            path = (a,b) if root in (a,b) else (a,root,b)
            rows.append((folder.name,path,result))
    if roots != {1,2,3}:
        raise ValueError('Для сравнения нужны все три корня.')
    return rows


def summarize(folders, extra=()):
    """Суммировать оба направления, не усредняя проценты разных серий."""
    rows = compare(folders)
    if len({p.resolve() for p in [*folders, *extra]}) != len(folders) + len(extra):
        raise ValueError('Повтор каталога измерений.')
    if extra:
        ids, _, _ = phase(folders[0])
        for folder in extra:
            other, root, samples = phase(folder, [(2,3), (3,2)])
            if ids != other or root != 1 or samples[2,3]['sent'] != samples[3,2]['sent']:
                raise ValueError('Для дополнительного замера нужна пара 02–03 через 01.')
            rows.extend((folder.name, (a,1,b), counts) for (a,b), counts in samples.items())
    totals = {}
    for _, path, result in rows:
        key = min(path, path[::-1])
        rx, tx = totals.get(key, (0, 0))
        totals[key] = rx + result['received'], tx + result['sent']
    return totals


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directories', nargs='+', type=Path)
    parser.add_argument('--summary', action='store_true')
    parser.add_argument('--extra23', type=Path, action='append', default=[])
    args = parser.parse_args()
    try:
        if args.summary or args.extra23:
            for path,(rx,tx) in sorted(summarize(args.directories, args.extra23).items()):
                print(' ↔ '.join(map(str,path)), f'{rx}/{tx}')
        else:
            for stage,path,result in compare(args.directories):
                print(stage,' → '.join(map(str,path)),f"{result['received']}/{result['sent']}")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
