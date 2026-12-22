"""Измерение времени разбора активных заданий без вызова полученных функций."""
from concurrent.futures import ThreadPoolExecutor
import re
import statistics

import fleet
from peer_discovery import _request
from peer_signals import IDS

NAMED = ('fresh-edge-guard-v1', 'fresh-edge-v1')


def schedule(n):
    jobs = {'FM-observe-v1-send': 2, 'FM-observe-v1-read': 5, 'FM-clock-v2': 5}
    if n in (1, 2):
        jobs.update(dict.fromkeys(NAMED, 1))
    if n == 1:
        jobs['fresh-pair-01-02'] = 1
    if n == 3:
        jobs['fresh-radio03'] = 1
    if n not in IDS:
        raise ValueError('Неизвестный узел')
    return jobs


def query(n, rounds):
    if type(rounds) is not int or not 3 <= rounds <= 9:
        raise ValueError('Нужно от 3 до 9 повторов')
    steps = [':put [/system routerboard get serial-number]', ':put [/system resource get board-name]']
    for name, seconds in schedule(n).items():
        selector = f'[/system scheduler find where name="{name}" and !disabled and interval={seconds}s]'
        steps.append(f':if ([:len {selector}] != 1) do={{:error "schedule"}}')
        if name in NAMED:
            steps.append(f':if ([/system scheduler get {selector} on-event] != "/system script run {name}") do={{:error "wrapper"}}')
            source = f'[/system script get [find where name="{name}"] source]'
        else:
            source = f'[/system scheduler get {selector} on-event]'
        # Значение :parse остаётся локальным. Не подставляем текст в SSH-команду.
        steps.append(':do { :local fmText ' + source +
                     f'; :for fmI from=1 to={rounds} do={{'
                     ':local fmElapsed [:time {:local fmUnused [:parse $fmText]}]; '
                     f':put ("{name}|".[:len $fmText]."|".[:tonsec $fmElapsed]); '
                     ':delay 2170ms } }')
    return '; '.join(steps + [':put "END"'])


def summarize(n, lines, rounds):
    jobs = schedule(n)
    if len(lines) != len(jobs)*rounds + 1 or lines[-1] != 'END':
        raise ValueError('Неполное окно')
    result = {}
    for i, (name, seconds) in enumerate(jobs.items()):
        samples = []
        lengths = set()
        for row in lines[i*rounds:(i+1)*rounds]:
            m = re.fullmatch(re.escape(name) + r'\|([1-9][0-9]{0,4})\|([1-9][0-9]{0,11})', row)
            if not m:
                raise ValueError('Некорректный отсчёт')
            lengths.add(int(m[1]))
            samples.append(int(m[2])/1e6)
        if len(lengths) != 1:
            raise ValueError('Изменилась длина')
        median = statistics.median(samples)
        result[name] = dict(length=lengths.pop(), interval_s=seconds,
                            median_ms=round(median, 3), max_ms=round(max(samples), 3),
                            weighted_ms_per_s=round(median/seconds, 3))
    return result


def run(base, rows, rounds):
    roster = {r['id']:r for r in rows if r['role']=='mesh' and not r.get('staged')}
    if set(roster) != set(IDS):
        raise ValueError('Нужна действующая тройка')
    commands = {n:query(n, rounds) for n in IDS}

    def one(n):
        raw = _request(base, n, commands[n], timeout=30+rounds*25)
        if not raw:
            return dict(state='unreachable-or-error')
        try:
            serial, model, *lines = raw.strip().splitlines()
            if model not in fleet.PROFILES[roster[n]['model']][0] or not fleet.registry(base, rows, serial, n):
                return dict(state='wrong-board')
            return dict(state='ok', parse_only=summarize(n, lines, rounds))
        except ValueError:
            return dict(state='invalid')

    with ThreadPoolExecutor(3) as pool:
        nodes = dict(zip(IDS, pool.map(one, IDS)))
    return dict(rounds=rounds, nodes=nodes, complete=all(x['state']=='ok' for x in nodes.values()), applied=False)
