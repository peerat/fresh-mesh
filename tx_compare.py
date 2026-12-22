"""Сравнение штатного режима, временной коррекции и возврата на одном пути."""
import json
from path_review import metrics, window, NODES
from peer_monitor import seconds
from tx_profile import RATES


def phase(rows):
    if len(rows) != 2:
        raise ValueError('Нужны два окна')
    ages, levels = [], []
    samples = []
    for row in rows:
        samples.append(window(row, 'A'))
        for side in ('begin','end'):
            peers = row[side][2][2]
            if len(peers) != 1:
                raise ValueError('Ожидался один сосед на 03')
            ages.append(seconds(peers[0]['uptime']))
            levels.append(int(peers[0]['signal-strength'].removesuffix('dBm')))
    delivery = {}
    for i,node in enumerate(NODES):
        aggregate = metrics(rows[0]['rx'][i]+rows[1]['rx'][i])
        aggregate['longest'] = max(s['nodes'][node]['longest'] for s in samples)
        delivery[node] = aggregate
    return dict(delivery=delivery, rx03_dbm=levels, wds_age_s=ages,
                stable=all(b-a >= minimum for a,b,minimum in zip(ages,ages[1:],(29,0,29))),
                windows03=[s['nodes']['03'] for s in samples])


def review(folder):
    """Без подтверждения режимов выводим только контрольные окна."""
    if (folder/'powers.json').exists():
        before, reduced = json.loads((folder/'powers.json').read_text())
        if (set(before) != set(RATES) or set(reduced) != set(RATES) or
                any(type(before[k]) is not int or type(reduced[k]) is not int
                    or not 5 <= before[k] <= 24 or before[k]-reduced[k] != 2 for k in RATES)):
            raise ValueError('Шаг мощности не подтверждён на всех скоростях')
        labels, profile = 'ABC', 'manual_table'
    elif any((folder/f'{label}-rates.json').exists() for label in 'HL'):
        for label,level in [('H',20),('L',18)]:
            rates = json.loads((folder/f'{label}-rates.json').read_text())
            if set(rates) != set(RATES) or set(rates.values()) != {level}:
                raise ValueError('Фиксированная мощность не подтверждена')
        labels, profile = 'AHLC', 'fixed_20_18'
    else:
        labels, profile = 'AC', 'controls_only'
    results = {label:phase([json.loads((folder/f'{label}{n}.json').read_text())
                            for n in (0,1)]) for label in labels}
    return dict(profile=profile, phases=results, applied=False)
