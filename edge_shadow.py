"""Сравнение расчёта на каждой RouterOS с локальной моделью. Только SSH-чтение."""
from concurrent.futures import ThreadPoolExecutor
import time
from itertools import product

import fleet
import peer_discovery as discovery
import peer_health as health
from peer_edge import Report, Window, proposal, members
from peer_signals import IDS

OWNER = 1


def ballot(links, owner, local=None):
    ids = members(list(links))
    if (len(ids) < 2 or type(owner) is not int or owner not in ids
            or any(type(v) is not bool for v in links.values())
            or local is not None and (type(local) is not int or local not in ids)):
        raise ValueError('Неверный вектор ETH5')
    code = [':local fmCount 0', f':local fmTarget {owner}']
    for i in ids:
        flag = '[/interface ethernet get ether5 running]' if i == local else str(links[i]).lower()
        code.append(f':if ({flag}) do={{ :set fmCount ($fmCount + 1); :set fmTarget {i} }}')
    code += [':if ($fmCount > 1) do={ :set fmTarget 0 }',
             ':put ("V|".$fmCount."|".$fmTarget)']
    return '{ ' + '; '.join(code) + ' }'


def cases():
    for vector in product((False, True), repeat=len(IDS)):
        links = dict(zip(IDS, vector))
        reports = [Report(i, links[i], False, False) for i in IDS]
        _, target = proposal(IDS, OWNER, OWNER, reports)
        yield ballot(links, OWNER), f'V|{sum(vector)}|{target or 0}'


def query(links=None, local=None):
    # Only validated numeric IDs are interpolated. Each board checks its own carrier.
    commands = [':put [/system routerboard get serial-number]',
                ':put [/system resource get board-name]',
                ':put [/interface ethernet get ether5 running]',
                '/ip dhcp-server print count-only where !disabled',
                '/interface mesh port print count-only where interface=ether5 and !disabled',
                '/interface mesh port print count-only where interface=ether5 and mesh=field-l2 and comment=FM-eth5',
                '/interface mesh port print count-only where interface=ether5',
                '/interface bridge port print count-only where interface=ether5',
                '/ip dhcp-server print count-only where !disabled and interface=field-l2 and name=field-dhcp']
    if links is not None:
        if set(links) != set(IDS):
            raise ValueError('Неверный состав')
        commands.append(ballot(links, OWNER, local))
    else:
        commands.extend(code for code, _ in cases())
    return '; '.join(commands)


def parse(base, rows, n, raw, voting):
    lines = raw.strip().splitlines()
    if not voting and lines[9:] != [expected for _, expected in cases()]:
        raise ValueError('Ошибка тестовых расчётов')
    if voting and len(lines) != 10:
        raise ValueError('Ответ ETH5')
    serial, board, link, dhcp, opened, tagged, total, bridged, known = lines[:9]
    row = next(r for r in rows if r['id']==n)
    if board not in fleet.PROFILES[row['model']][0] or not fleet.registry(base, rows, serial, n):
        raise ValueError('Не совпадает плата')
    if (link not in ('true','false') or dhcp not in ('0','1') or opened not in ('0','1')
            or (tagged,total,bridged) != ('1','1','0') or known != dhcp or (n != OWNER and dhcp != '0')):
        raise ValueError('Неизвестная конфигурация')
    return Report(n,link=='true',dhcp=='1',opened=='1'), lines[9] if voting else None


def run(base, rows):
    if {r['id'] for r in rows if r['role']=='mesh' and not r.get('staged')} != set(IDS):
        raise ValueError('Наблюдение только на установленной тройке')
    blocked = dict(phase='hold', applied=False, consistent=False)
    window = Window(IDS, OWNER)
    with ThreadPoolExecutor(len(IDS)) as pool:
        def frame(links=None):
            def one(n):
                result = health.read(base,rows,n)
                if result['state'] != 'ok':
                    raise ValueError('Нет карты')
                raw = discovery._request(base,n,query(links,n))
                if not raw:
                    raise ValueError('Нет ответа')
                return result, *parse(base,rows,n,raw,links is not None)
            started = time.monotonic()
            received = list(pool.map(one, IDS))
            if time.monotonic()-started > 6:
                raise ValueError('Устаревший раунд')
            states, reports, votes = zip(*received)
            return dict(zip(IDS,states)), reports, votes

        try:
            start = time.monotonic()
            first, before, _ = frame()
            links = {r.node:r.link for r in before}
            time.sleep(7)
            last, after, votes = frame(links)
            if time.monotonic()-start > 19 or not health.compare(first,last)['consistent']:
                return dict(blocked, reason='unstable-map')
        except (ValueError, StopIteration):
            return dict(blocked, reason='missing-or-invalid-report')
    if before != after:
        return dict(blocked, reason='transition')
    root = last[OWNER]['root']
    if any(v['root'] != root for v in [*first.values(),*last.values()]):
        return dict(blocked,reason='different-centers')
    mode, target = proposal(IDS,OWNER,root,after)
    expected = f'V|{sum(links.values())}|{target or 0}'
    if any(v != expected for v in votes):
        return dict(blocked,reason='different-votes')
    window.step(1,root,before,first[OWNER]['edges'])
    result = window.step(2,root,after,last[OWNER]['edges'])
    return dict(result, consistent=True, links=links, votes=dict(zip(IDS,votes)),
                transport='ssh-relay', controller='FM-live-v1', synthetic_cases_per_board=2**len(IDS))
