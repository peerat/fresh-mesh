"""Два чтения FM-ack-v1, независимая проверка служб. Разрешений не выдаёт."""
from concurrent.futures import ThreadPoolExecutor
import re
import time

import edge_ack as ack
import fleet
import peer_discovery as discovery
from peer_health import seconds
from peer_signals import IDS


def parse(raw):
    lines = raw.strip().splitlines()
    if len(lines) not in (8,9) or lines[-1]!='END':
        raise ValueError('Неполный ответ')
    uptime,link,dhcp,opened,read,jobs,rules=lines[:7]
    if (link not in ('false','true') or dhcp not in ('0','1') or opened not in ('0','1')
            or not read.isdigit() or jobs!='1' or rules!='16'):
        raise ValueError('Изменён профиль')
    if len(lines)==8 or lines[7]=='incomplete':
        return dict(state='incomplete')
    stamp,center,links,seen=lines[7].split('|')
    if center not in ('1','2','3') or links not in ack.BITS or not re.fullmatch('[01]{3}',seen):
        raise ValueError('Неверное состояние')
    age=seconds(uptime)-seconds(stamp)
    return dict(state='ok' if 0<=age<=28 else 'stale',uptime=seconds(uptime),age=age,
                link=link=='true',dhcp=dhcp=='1',opened=opened=='1',
                read=int(read),center=int(center),links=links,seen=seen)


def compare(first,last):
    hold=dict(consistent=False,phase='hold',authorized=False,applied=False)
    for frame in (first,last):
        if set(frame)!=set(IDS) or any(v.get('state')!='ok' for v in frame.values()):
            return dict(hold,reason='incomplete-or-stale')
    center=last[1]['center']
    links=last[1]['links']
    seen=last[1]['seen']
    target=ack.BITS.index(links) or center
    mode='local' if links=='000' else 'external'
    for n in IDS:
        a,b=first[n],last[n]
        if (any(a[k]>=b[k] for k in ('uptime','read'))
                or a['uptime']-a['age']>=b['uptime']-b['age']):
            return dict(hold,reason='no-progress')
        for v in (a,b):
            if (v['center'],v['links'],v['seen'])!=(center,links,seen):
                return dict(hold,reason='different-views')
            active=seen[n-1]=='1'
            if (v['link']!=(links[n-1]=='1') or (active and target!=n)
                    or v['dhcp']!=(active and mode=='local')
                    or v['opened']!=(active and mode=='external')):
                return dict(hold,reason='service-mismatch')
    return dict(consistent=True,phase='all-closed' if seen=='000' else 'matching',
                center=center,links=links,active=seen,mode=mode,target=target,
                authorized=False,applied=False)


def run(base,rows):
    roster={r['id']:r for r in rows if r['role']=='mesh' and not r.get('staged')}
    if set(roster)!=set(IDS):
        raise ValueError('Только 01–03')
    def one(n):
        raw=discovery._request(base,n,ack.query(n))
        if not raw:
            return dict(state='unreachable')
        try:
            serial,board,*body=raw.strip().splitlines()
            if board not in fleet.PROFILES[roster[n]['model']][0] or not fleet.registry(base,rows,serial,n):
                return dict(state='wrong-board')
            return parse('\n'.join(body))
        except ValueError:
            return dict(state='invalid')
    with ThreadPoolExecutor(3) as pool:
        def frame():
            start=time.monotonic()
            result=dict(zip(IDS,pool.map(one,IDS)))
            return result if time.monotonic()-start<=6 else {}
        first=frame()
        time.sleep(21)
        return compare(first,frame())
