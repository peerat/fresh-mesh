"""Оценка каналов и следующий пробный шаг TX. Только расчёт, без команд RouterOS."""
from collections import defaultdict
from math import isfinite

# Стендовые пороги, не паспортные ограничения конкретного радиомодуля.
TARGET_LOSS = 0.001
MIN_PROBES = 3000
COOLDOWN = 900
STEP_DB = 2


def _validate_graph(keys):
    edges = set()
    for key in keys:
        a, b = (int(v) for v in key.split('-'))
        if a <= 0 or b <= 0 or a == b or key != f'{a}-{b}':
            raise ValueError('Неверные идентификаторы')
        edges.add((a,b))
    if not edges or edges != {(b,a) for a,b in edges}:
        raise ValueError('Нет обратных измерений')
    nodes = {a for a,b in edges}
    seen = {min(nodes)}
    while True:
        more = {b for a,b in edges if a in seen} - seen
        if not more:
            break
        seen.update(more)
    if seen != nodes:
        raise ValueError('Радиосеть разделена')
    return nodes


def evaluate(samples, current, allowed):
    """samples — независимые окна одинаковой нагрузки с одним графом."""
    allowed = set(allowed)
    if current not in allowed or not samples:
        raise ValueError('Нет исходного канала или измерений')
    groups = defaultdict(list)
    paths = set(samples[0]['ping'])
    links = set(samples[0]['radio']['links'])
    nodes = _validate_graph(links)
    if _validate_graph(paths) != nodes or not links <= paths:
        raise ValueError('Нет измерений для каждой линии')
    sizes = {p: d['sent'] for p, d in samples[0]['ping'].items()}
    last = 0
    for sample in samples:
        f, radio, ping = sample['mhz'], sample['radio'], sample['ping']
        start, end = sample['start'], sample['end']
        if (not isfinite(start) or not isfinite(end) or not last <= start < end
                or f not in allowed or set(ping) != paths or set(radio['links']) != links):
            raise ValueError('Изменился граф, частота вне профиля или окна перекрываются')
        last = end
        failed = bool(sample['disconnects'])
        if {int(n) for n in radio['nodes']} != nodes:
            raise ValueError('Неполный состав узлов')
        if (radio['count'] < 2 or max(radio[k] for k in ('start_gap','max_gap','end_gap')) > 5
                or any(v['errors'] for v in radio['nodes'].values())):
            raise ValueError('Неполный опрос')
        for link in radio['links'].values():
            failed |= bool(link['missing'] or link['uptime_drops'])
        losses, delays = {}, {}
        for p, d in ping.items():
            sent, received, delay = d['sent'], d['received'], d['p95_ms']
            if not (type(sent) is type(received) is int and sent == sizes[p] and
                    sent > 0 and 0 <= received <= sent):
                raise ValueError('Несопоставимые серии')
            if received and (delay is None or not isfinite(delay) or delay < 0):
                raise ValueError('Неверный RTT')
            if not received:
                failed = True
            losses[p] = (sent-received)/sent
            delays[p] = delay if received else 0
        groups[f].append((failed, losses, delays))
    scores = {}
    for f, rows in groups.items():
        worst = {p: max(loss[p] for _,loss,_ in rows) for p in paths}
        delay = {p: max(rtt[p] for _,_,rtt in rows) for p in paths}
        scores[f] = dict(windows=len(rows), interrupted=any(r[0] for r in rows),
                         worst_loss=max(worst.values()), worst_p95_ms=max(delay.values()),
                         by_path=worst, p95_by_path=delay,
                         probes_min=len(rows)*min(sizes.values()))
    if set(scores) != allowed or any(s['windows'] < 2 for s in scores.values()):
        return dict(action='hold', reason='repeat', current=current, scores=scores, members=sorted(nodes))
    order = sorted(scores, key=lambda f: (scores[f]['interrupted'], scores[f]['worst_loss'],
                                          scores[f]['worst_p95_ms'], f != current, f))
    best = order[0]
    old, new = scores[current], scores[best]
    result = dict(action='hold', current=current, ranking=order, scores=scores, members=sorted(nodes))
    if new['interrupted']:
        return dict(result, reason='unstable')
    if best == current:
        return dict(result, reason='current_best')
    # Защита от флуктуаций. Недостаточно одного удачного среднего результата.
    margin = (old['interrupted'] or new['worst_loss'] + 0.005 <= old['worst_loss'] or
              new['worst_p95_ms'] <= old['worst_p95_ms'] * 0.8)
    worse = any(new['by_path'][p] > old['by_path'][p] or
                new['p95_by_path'][p] > old['p95_by_path'][p] * 1.1 for p in paths)
    if not margin or (worse and not old['interrupted']):
        return dict(result, reason='margin_or_regression')
    if new['worst_loss'] > TARGET_LOSS or new['probes_min'] < MIN_PROBES:
        return dict(result, reason='validate_candidate', candidate=best)
    return dict(result, action='suggest_channel', candidate=best, reason='repeatable')


def tx_feedback(samples, neighbors, reduced=()):
    """neighbors[tx] — все ожидаемые приёмники, включая резервные.
    Ключ RX-TX соответствует локальной статистике на RX, не маршруту ping.
    """
    if len(samples) < 2 or len({s['mhz'] for s in samples}) != 1:
        return {}
    expected = {(rx, tx) for tx, peers in neighbors.items() for rx in peers}
    if (not expected or any(not peers for peers in neighbors.values()) or
            any(rx == tx or (tx,rx) not in expected for rx,tx in expected)):
        raise ValueError('Нужны подтверждённые двусторонние линии')
    keys = {f'{rx}-{tx}' for rx,tx in expected}
    if _validate_graph(keys) != set(neighbors):
        return {}
    last = 0
    for sample in samples:
        if not last <= sample['start'] < sample['end']:
            return {}
        last = sample['end']
        radio = sample['radio']
        if (sample['disconnects'] or set(radio['links']) != keys or
                {int(n) for n in radio['nodes']} != set(neighbors) or
                any(n['errors'] for n in radio['nodes'].values()) or
                max(radio[k] for k in ('start_gap','max_gap','end_gap')) > 5):
            return {}
        for link in radio['links'].values():
            if link['missing'] or link['uptime_drops']:
                return {}
            for field in ('signal-strength', 'signal-to-noise'):
                stat = link[field]
                if (not stat or stat['count'] != radio['count'] or stat['count'] < 2
                        or not all(isfinite(stat[k]) for k in ('low','median','high'))
                        or not stat['low'] <= stat['median'] <= stat['high']):
                    return {}
    out = {}
    for tx, peers in neighbors.items():
        # Защищаем самого слабого получателя и требуем повторяемость.
        limits = []
        for sample in samples:
            incoming = [sample['radio']['links'][f'{rx}-{tx}'] for rx in peers]
            limits.append((min(x['signal-strength']['median'] for x in incoming),
                           min(x['signal-strength']['low'] for x in incoming),
                           min(x['signal-to-noise']['low'] for x in incoming)))
        weak = all(m < -70 or snr < 18 for m,_,snr in limits)
        strong = all(m > -40 and low >= -60 and snr >= 25 for m,low,snr in limits)
        if weak:
            decision = 'restore_default' if tx in reduced else 'check_path'
        elif strong:
            decision = 'trial_lower'
        else:
            decision = 'hold'
        out[tx] = dict(action=decision, weakest_dbm=min(r[1] for r in limits),
                       min_snr=min(r[2] for r in limits),
                       delta_db=-STEP_DB if decision == 'trial_lower' else 0)
    return out


def propose(channel, feedback, *, members, ready, wired, cooldown_seconds,
            generation, client_clear, rollback_ready):
    """Одна переменная за шаг. Возвращает предложение, не команды."""
    hold = dict(action='hold', current=channel['current'])
    if channel.get('reason') == 'campaign_stopped':
        return dict(hold, reason='campaign_stopped')
    if (type(generation) is not int or generation < 1 or
            not members or set(members) != set(channel['members'])
            or set(members) != set(ready) or set(members) != set(wired)
            or not all(ready[n] == generation for n in members)
            or client_clear is not True or rollback_ready is not True):
        return dict(hold, reason='not_ready')
    if not isfinite(cooldown_seconds) or cooldown_seconds < COOLDOWN:
        return dict(hold, reason='cooldown')
    if channel['action'] == 'suggest_channel':
        return dict(hold, action='trial_channel', mhz=channel['candidate'])
    if channel['reason'] != 'current_best' or set(feedback) != set(members):
        return dict(hold, reason=channel['reason'])
    if any(v['action'] == 'check_path' for v in feedback.values()):
        return dict(hold, reason='weak_neighbor')
    for action in ('restore_default','trial_lower'):
        for node in sorted(members):
            if feedback[node]['action'] == action:
                return dict(hold, action=action, node=node, delta_db=feedback[node]['delta_db'])
    return dict(hold, reason='no_step')
