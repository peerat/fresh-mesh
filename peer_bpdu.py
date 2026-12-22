"""Разбор двух одиночных /interface bridge port monitor ... once."""
import argparse
import re
from pathlib import Path


def fields_from(raw):
    fields = {}
    for line in raw.splitlines():
        key, sep, value = line.strip().partition(':')
        if not sep:
            continue
        if key in fields:
            raise ValueError('Повтор поля в снимке.')
        fields[key] = value.strip()

    return fields


def inspect_port(raw, *, blocked=False, cost=100):
    fields = fields_from(raw)
    state = 'no' if blocked else 'yes'
    expected = {'status': 'in-bridge', 'edge-port': 'no', 'sending-rstp': 'yes',
                'learning': state, 'forwarding': state, 'actual-path-cost': str(cost)}
    for key, value in expected.items():
        if fields.get(key) != value:
            raise ValueError(f'Ожидалось {key}={value} на одном порту.')
    counts = re.fullmatch(r'([0-9]+)/([0-9]+)', fields.get('tx-rx-bpdu', ''))
    if not counts or min(map(int, counts.groups())) < 1:
        raise ValueError('Нет подтверждения передачи и приёма BPDU.')
    return fields.get('role')


def check_pair(first, second):
    roles = {inspect_port(first), inspect_port(second)}
    if roles != {'designated-port', 'root-port'}:
        raise ValueError('Роли концов линии не согласованы.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('snapshots', type=Path, nargs=2)
    args = parser.parse_args()
    try:
        check_pair(*(path.read_text() for path in args.snapshots))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print('Роли и счётчики BPDU согласованы. Проверена только одна линия.')
