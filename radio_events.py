"""Привязка сообщений legacy wireless к часам сборщика без изменения RouterOS."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re

STAMP = '%Y-%m-%d %H:%M:%S'
EVENT = re.compile(
    r'^\s*(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\s+wireless,info\s+'
    r'02:FE:AC:CE:10:0([123])@vpeer: (connected|disconnected|reassociating)(?:, (.*))?$')


def events(raw):
    timestamp, date, clock, uptime, *rows = raw.splitlines()
    # Локальные показания одной платы вычитаются без предположения о часовом поясе.
    anchor = datetime.strptime(date + ' ' + clock, STAMP)
    sampled = float(timestamp)
    elapsed = re.fullmatch(r'(?:(\d+)w)?(?:(\d+)d)?(\d+):(\d\d):(\d\d)', uptime)
    if not elapsed:
        raise ValueError('Неизвестный формат uptime')
    age = sum(int(n or 0)*factor for n, factor in
              zip(elapsed.groups(), (604800, 86400, 3600, 60, 1)))
    for row in rows:
        match = EVENT.fullmatch(row)
        if not match:
            continue
        stamp, peer, action, detail = match.groups()
        delta = (anchor - datetime.strptime(stamp, STAMP)).total_seconds()
        if delta < -1 or delta > age + 1:
            raise ValueError('Событие вне текущей загрузки, проверьте часы платы')
        detail = detail or ''
        reason = next((key for key in ('no beacons received', 'disabling', 'ok',
                        'received deauth', 'connect-list changed')
                       if detail == key or detail.startswith(key + ',') or
                       detail.startswith(key + ':')), None)
        signal = re.search(r'signal strength (-?\d+)\b', detail)
        yield dict(utc=datetime.fromtimestamp(sampled-delta, timezone.utc).isoformat(
                       timespec='seconds'), peer=int(peer), action=action, reason=reason,
                   dbm=int(signal[1]) if signal else None)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('log', type=Path)
    args = parser.parse_args()
    try:
        for event in events(args.log.read_text()):
            print(json.dumps(event))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
