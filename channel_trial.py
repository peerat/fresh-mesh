"""Офлайн-сверка проходов каналов на стенде 01–02, 01–03."""
import json
from datetime import datetime
import re

from peer_window import window
from power_trial import interval
from radio_events import events


def phases(folder):
    manifest = json.loads((folder / 'phases.json').read_text())
    if not manifest:
        raise ValueError('Нет фаз')
    with (folder / 'radio.jsonl').open() as stream:
        rows = [json.loads(line) for line in stream]
    seen = set()
    previous = 0
    result = []
    for item in manifest:
        label, freq, count = (item[k] for k in ('label', 'freq', 'count'))
        start, end = item['start'], item['end']
        if (not re.fullmatch('[A-Z]', label) or label in seen or start <= previous
                or freq not in (2412, 2437, 2462) or count != 2):
            raise ValueError('Неверный или повторный этап')
        previous = end
        seen.add(label)
        breaks = []
        for node in (1, 2, 3):
            state = (folder / f'{label}-{node}.txt').read_text()
            if state.splitlines()[0] != 'default' or not re.search(
                    rf'(?m)^\s*channel:\s+{freq}/20/', state):
                raise ValueError('Неверный профиль')
            for event in events((folder / f'log{node}-{label}').read_text()):
                if (start <= datetime.fromisoformat(event['utc']).timestamp() <= end
                        and event['action'] == 'disconnected'):
                    breaks.append([node, event['peer'], event['reason']])
        radio = interval(rows, start, end, 'default', frequency=freq)
        ping = window(folder, [f'star{label}{i+1}' for i in range(count)])
        result.append(dict(label=label, mhz=freq, start=start, end=end,
                           radio=radio, ping=ping, disconnects=breaks))
    return result


def review(folder):
    from radio_policy import evaluate, tx_feedback
    observations = phases(folder)
    frequencies = {2412, 2437, 2462}
    current = 2462
    channel = evaluate(observations, current, frequencies)
    latest = [s for s in observations if s['mhz'] == current]
    feedback = tx_feedback(latest, {1: [2, 3], 2: [1], 3: [1]})
    stopped = (folder / 'abort').exists()
    if stopped:
        channel = dict(channel, action='hold', reason='campaign_stopped',
                       measurement_reason=channel['reason'])
    return dict(channel=channel, tx_on_current=feedback, applied=False,
                campaign_stopped=stopped,
                phases=[dict(label=s['label'], mhz=s['mhz'], seconds=round(s['end']-s['start'],1),
                             received=sum(p['received'] for p in s['ping'].values()),
                             sent=sum(p['sent'] for p in s['ping'].values()),
                             disconnects=len(s['disconnects'])) for s in observations])
