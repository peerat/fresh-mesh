"""Снимок конфигурации владельца и занятости пула. Без идентификаторов клиентов."""
from concurrent.futures import ThreadPoolExecutor
from ipaddress import IPv4Address
import time

from edge_handoff import POOL
from peer_signals import IDS
import fleet
import peer_discovery as discovery


def query(n):
    commands = [':put [/system routerboard get serial-number]',
                ':put [/system resource get board-name]',
                '/ip dhcp-server print count-only where !disabled',
                '/interface mesh port print count-only where interface=ether5 and !disabled',
                ':put [/interface ethernet get ether5 running]',
                '/ip dhcp-server lease print count-only',
                ':foreach r in=[/ip dhcp-server lease find] do={ '
                ':put ("L|".[/ip dhcp-server lease get $r address]."|".[/ip dhcp-server lease get $r dynamic]) }']
    if n==1:
        commands.extend(['/ip dhcp-server print count-only where name=field-dhcp and !disabled and interface=field-l2 and address-pool=field-pool',
                         ':put [/ip pool get [find where name=field-pool] ranges]',
                         ':put [/ip dhcp-server get [find where name=field-dhcp] lease-time]'])
    return '; '.join(commands+[':put "END"'])


def parse(n, lines):
    if len(lines)<5 or lines[-1]!='END' or lines[:3]!=[str(int(n==1)),'0','false']:
        raise ValueError('Ожидался локальный режим 01')
    if n==1:
        if lines[-4:-1]!=['1','10.77.33.100-10.77.33.249','01:00:00']:
            raise ValueError('Профиль пула изменился')
        lines=lines[:-4]
    else:
        lines=lines[:-1]
    if not lines[3].isdigit() or int(lines[3])!=len(lines[4:]):
        raise ValueError('Неполная таблица')
    entries=[]
    for line in lines[4:]:
        tag,address,dynamic=line.split('|')
        ip=IPv4Address(address)
        if tag!='L' or dynamic not in ('true','false') or ip not in fleet.LAN:
            raise ValueError('Неизвестная аренда')
        entries.append((ip.packed[-1],dynamic=='true'))
    return tuple(sorted(entries))


def run(base,rows):
    roster={r['id']:r for r in rows if r['role']=='mesh' and not r.get('staged')}
    if set(roster)!=set(IDS):
        raise ValueError('Профиль только для 01–03')
    def sample(n):
        raw=discovery._request(base,n,query(n))
        if not raw:
            raise ValueError('Нет ответа')
        serial,board,*lines=raw.strip().splitlines()
        if board not in fleet.PROFILES[roster[n]['model']][0] or not fleet.registry(base,rows,serial,n):
            raise ValueError('Не подтверждена плата')
        return parse(n,lines)

    blocked=dict(applied=False,authorized=False,stable=False)
    try:
        with ThreadPoolExecutor(3) as pool:
            start=time.monotonic()
            first=list(pool.map(sample,IDS))
            time.sleep(2)
            second=list(pool.map(sample,IDS))
            if first!=second or time.monotonic()-start>14:
                return dict(blocked,reason='transition-or-timeout')
    except ValueError:
        return dict(blocked,reason='missing-or-unexpected-profile')
    excluded=POOL.intersection(ip for table in first for ip,_ in table)
    summary={n:dict(static=sum(not dyn for _,dyn in t),dynamic=sum(dyn for _,dyn in t))
             for n,t in zip(IDS,first)}
    return dict(stable=True,owner=1,rows=summary,excluded_in_pool=len(excluded),
                pool_size=len(POOL),configured_lease_seconds=3600,authorized=False,applied=False)
