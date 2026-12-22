"""Сверка двух раундов самостоятельной работы FM-edge-view-v1."""
from concurrent.futures import ThreadPoolExecutor
import time
import re

import edge_wire as wire
import fleet
import peer_discovery as discovery
from peer_health import seconds
from peer_edge import Report, proposal

IDS = wire.IDS


def parse(raw):
    lines = raw.strip().splitlines()
    if len(lines) not in (7,8) or lines[-1] != 'END':
        raise ValueError('Неполный ответ')
    uptime, local, send, read, jobs, rules = lines[:6]
    if (local not in ('true','false') or not send.isdigit() or not read.isdigit()
            or (jobs,rules) != ('2','8')):
        raise ValueError('Не совпадает профиль')
    if len(lines) == 7 or lines[6]=='incomplete':
        return dict(state='incomplete')
    stamp, bits, target = lines[6].split('|')
    if not re.fullmatch('[01]{3}',bits) or not re.fullmatch('[0-3]',target):
        raise ValueError('Неверный ответ')
    age = seconds(uptime)-seconds(stamp)
    return dict(state='ok' if 0<=age<=9 else 'stale', uptime=seconds(uptime),
                age=age,send=int(send),read=int(read),local=local=='true',
                bits=bits,target=int(target))


def compare(first,last):
    blocked = dict(consistent=False,mode='hold',target=None,applied=False)
    if any(set(f)!=set(IDS) or any(v.get('state')!='ok' for v in f.values()) for f in (first,last)):
        return dict(blocked, reason='incomplete')
    for n in IDS:
        a,b = first[n],last[n]
        if (any(b[k]<=a[k] for k in ('uptime','send','read'))
                or b['uptime']-b['age']<=a['uptime']-a['age']):
            return dict(blocked,reason='no-progress')
    bits = ''.join(str(int(last[n]['local'])) for n in IDS)
    reports = [Report(n,last[n]['local'],False,False) for n in IDS]
    # Link-only recommendation. Topology/leases are separate gates for any future actuator.
    mode,target = proposal(IDS,1,1,reports)
    for frame in (first,last):
        if any(v['bits']!=bits or v['target']!=(target or 0) or
               v['local']!=last[n]['local'] for n,v in frame.items()):
            return dict(blocked,reason='transition-or-disagreement')
    return dict(consistent=True,mode=mode,target=target,links=bits,applied=False,
                samples={n:dict(age=last[n]['age'],sent=last[n]['send']-first[n]['send'],
                                polls=last[n]['read']-first[n]['read']) for n in IDS})


def run(base,rows):
    roster = {r['id']:r for r in rows if r['role']=='mesh' and not r.get('staged')}
    if set(roster)!=set(IDS):
        raise ValueError('Профиль только для 01–03')
    def one(n):
        raw = discovery._request(base,n,wire.query(n))
        if not raw:
            return dict(state='unreachable')
        try:
            serial,board,*rest = raw.strip().splitlines()
            if board not in fleet.PROFILES[roster[n]['model']][0] or not fleet.registry(base,rows,serial,n):
                raise ValueError('Плата')
            return parse('\n'.join(rest))
        except ValueError:
            return dict(state='invalid')
    with ThreadPoolExecutor(3) as pool:
        def frame():
            start=time.monotonic()
            result=dict(zip(IDS,pool.map(one,IDS)))
            return result if time.monotonic()-start<=6 else {}
        first=frame()
        time.sleep(7)
        return compare(first,frame())
