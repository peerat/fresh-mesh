"""Сверка коротких серий RouterOS :put [/ping ...] по ответам и тайм-аутам."""
import argparse
from itertools import groupby
from pathlib import Path
import re


def measure(raw):
    summaries = re.findall(r'(?m)^\s*sent=(\d+) received=(\d+) packet-loss=', raw)
    if not summaries:
        raise ValueError('Нет итогов ping')
    sent, received = map(int, summaries[-1])
    if not 0 < sent <= 65535 or raw.strip().splitlines()[-1].strip() != str(received):
        raise ValueError('Нет подтверждения итога RouterOS')
    rows = []
    targets = set()
    for line in raw.splitlines():
        parts = line.split()
        if len(parts) < 2 or not parts[0].isdigit():
            continue
        if int(parts[0]) != len(rows):
            raise ValueError('Пропуск или повтор номера')
        # Адрес в диагностике ICMP принадлежит отправителю ошибки.
        if (len(parts) == 7 and parts[5] == 'host'
                and parts[6] in ('unre...', 'unreachable')
                and parts[2].isdigit() and parts[3].isdigit()
                and re.fullmatch(r'(?:\d+(?:ms|us|s))+', parts[4])):
            rows.append(False)
            continue
        targets.add(parts[1])
        if parts[2:] == ['timeout']:
            rows.append(False)
        elif (len(parts) == 5 and parts[2].isdigit() and parts[3].isdigit()
              and re.fullmatch(r'(?:\d+(?:ms|us|s))+', parts[4])):
            rows.append(True)
        else:
            raise ValueError('Неизвестный статус или ошибка ICMP')
    if len(targets) != 1 or len(rows) != sent or sum(rows) != received:
        raise ValueError('Серия не согласуется с итогом')
    bursts = [len(list(group)) for ok, group in groupby(rows) if not ok]
    return dict(sent=sent, received=received, lost=sent-received,
                bursts=len(bursts), longest=max(bursts, default=0))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('files', nargs='+', type=Path)
    args = parser.parse_args()
    for path in args.files:
        try:
            print(path.name, measure(path.read_text()))
        except (ValueError, OSError) as exc:
            parser.error(f'{path.name} {exc}')
