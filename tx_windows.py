"""Стендовая оценка серий TX. Не подключается к устройствам."""
import json
from math import isfinite
from statistics import median

from peer_window import summarize
from radio_samples import report
from radio_policy import tx_feedback
from tx_profile import probe

NEIGHBORS = {1:[2,3], 2:[1], 3:[1]}
PATHS = ('1-2', '1-3')


def request(receiver):
    host, cmd = probe(1, receiver)
    return host, cmd.replace('interval=200ms count=40', 'interval=50ms count=200')


def packets(raws, receiver, *, batch_size=200):
    """Проверяем также стыки последовательных серий."""
    if batch_size not in (40,200) or receiver not in (2,3) or len(raws) != 5:
        raise ValueError('Неполное окно')
    result = summarize(raws)
    run = 0
    for raw in raws:
        seq = 0
        for line in raw.splitlines():
            parts = line.split()
            if len(parts) < 2 or not parts[0].isdigit():
                continue
            seq += 1
            if parts[1] != f'198.18.0.{receiver}':
                raise ValueError('Изменился получатель')
            if parts[2:] == ['timeout']:
                run += 1
                result['longest'] = max(run, result['longest'])
            elif parts[2] == '1400' and len(parts) == 5:
                run = 0
            else:
                raise ValueError('Неожиданная форма ответа')
        if seq != batch_size:
            raise ValueError('Изменилась длина серии')
    return result


def assess(windows, phase='A'):
    result = dict(action='hold', reason='incomplete', paths={})
    if phase not in ('A','B','C') or len(windows) != 3:
        return result
    if any(not 0 <= y['start'] - x['end'] <= 5 for x,y in zip(windows,windows[1:])):
        return dict(result, reason='window_gap')
    for w in windows:
        if (not all(isfinite(w['radio'][key]) and 0 <= w['radio'][key] <= 5
                    for key in ('start_gap','max_gap','end_gap'))
                or w['phase'] != phase or w['mhz'] != 2462 or set(w['ping']) != set(PATHS)
                or not 49 <= w['end']-w['start'] <= 90
                or w['radio']['count'] < 10):
            return result
    feedback = tx_feedback(windows, NEIGHBORS, {1} if phase == 'B' else ())
    if not feedback:
        return dict(result, reason='radio')
    result['rx'] = feedback[1]
    reason = None
    for path in PATHS:
        stats = [w['ping'][path] for w in windows]
        for s in stats:
            if (s['sent'] != 1000 or type(s['received']) is not int or not 0 < s['received'] <= 1000
                    or type(s['longest']) is not int or not 0 <= s['longest'] <= 1000-s['received']
                    or (s['received'] == 1000) != (s['longest'] == 0)
                    or not isfinite(s['p95_ms']) or s['p95_ms'] < 0):
                return result
        lost = [1000-s['received'] for s in stats]
        longest = max(s['longest'] for s in stats)
        pattern = ('repeated_excess' if sum(n > 1 for n in lost) >= 2 else
                   'single_excess' if max(lost) > 1 else 'isolated' if sum(lost) else 'clear')
        result['paths'][path] = dict(lost=lost,total=sum(lost), longest=longest,pattern=pattern,
                                    p95_ms=[s['p95_ms'] for s in stats])
        if longest > 1:
            reason = 'burst'
        elif max(lost) > 1:
            reason = reason or 'loss'
    if reason:
        return dict(result, reason=reason)
    if phase == 'A' and feedback[1]['action'] != 'trial_lower':
        return dict(result, reason='rx_margin')
    if phase == 'B' and (feedback[1]['weakest_dbm'] < -60 or feedback[1]['min_snr'] < 25):
        return dict(result, reason='rx_margin')
    return dict(result, action='trial_lower' if phase=='A' else 'observed', reason='within_limits')


def compare(a, b, c):
    phases = [assess(rows, label) for rows,label in zip((a,b,c),'ABC')]
    if any(x['action']=='hold' for x in phases) or a[-1]['end'] > b[0]['start'] or b[-1]['end'] > c[0]['start']:
        return 'inconclusive'
    for path in PATHS:
        before, trial, after = [p['paths'][path] for p in phases]
        if (trial['total'] > max(before['total'], after['total']) or
                median(trial['p95_ms']) > 1.1*max(median(before['p95_ms']), median(after['p95_ms']))):
            return 'possible_regression'
    return 'no_regression_observed'


def replay(folder, phase):
    """Сверяем сводки с исходными пингами и опросами обеих сторон."""
    windows = []
    cumulative = []
    for path in sorted(folder.glob(phase+'[123].json')):
        w = json.loads(path.read_text())
        rows = json.loads(path.with_suffix('.rows').read_text())
        cumulative.extend(rows)
        for t, duration, nodes in rows:
            if duration < 0 or not w['start'] <= t <= t+duration <= w['end']:
                raise ValueError('Опрос вне окна')
            for i, node in enumerate(nodes):
                expected = 'manual-table' if phase == 'B' and i == 0 else 'default'
                if (node['production'] != 0 or node['mode'] != expected
                        or not node['channel'].startswith('2462/20/')):
                    raise ValueError('Изменился профиль стенда')
        radio = report(rows)
        radio.update(start_gap=rows[0][0]-w['start'], end_gap=w['end']-rows[-1][0]-rows[-1][1])
        radio['nodes'] = {str(k):v for k,v in radio['nodes'].items()}
        if radio != w['radio']:
            raise ValueError('Не совпадает радиостатистика')
        across = report(cumulative)
        if any(v['uptime_drops'] or v['missing'] for v in across['links'].values()):
            w['disconnects'] = ['registration']
        for n in (2,3):
            raws = [(folder/f'{path.stem}-{n}-{j}.ping').read_text() for j in range(5)]
            if packets(raws,n) != w['ping'][f'1-{n}']:
                raise ValueError('Не совпадает статистика ping')
        windows.append(w)
    return windows


def control(folder):
    """Проверка с меньшей частотой отправки. Не допуск к изменению TX."""
    rows = []
    for k in (1,2,3):
        path = folder/f'D{k}.rows'
        if not path.exists():
            return None
        samples = json.loads(path.read_text())
        if any(node['mode'] != 'default' or node['production'] or
               not node['channel'].startswith('2462/20/')
               for _,_,nodes in samples for node in nodes):
            raise ValueError('Изменился профиль контроля')
        r = report(samples)
        scores = {}
        for n in (2,3):
            raws = [(folder/f'D{k}-{n}-{j}.ping').read_text() for j in range(5)]
            scores[f'1-{n}'] = packets(raws,n,batch_size=40)
        rows.append(dict(ping=scores, cpu01=r['nodes'][1]['cpu'], max_gap=r['max_gap'],
                         stable=all(not v['missing'] and not v['uptime_drops']
                                    for v in r['links'].values())))
    return rows


def review(folder):
    if not folder.is_dir() or not (folder/'A1.json').is_file():
        raise ValueError('Нет каталога испытания')
    series = [replay(folder,label) for label in 'ABC']
    phases = {label:assess(rows,label) for label,rows in zip('ABC',series)}
    comparison = compare(*series)
    if (folder/'abort').exists():
        phases['A'].update(action='hold', reason='aborted')
        comparison = 'inconclusive'
    return dict(phases=phases, comparison=comparison, control_200ms=control(folder),
                applied=False)
