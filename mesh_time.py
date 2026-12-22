"""Время пилота 01–03 через fm-observe. Не выполняет команды записи."""
from datetime import datetime, timezone, timedelta
from concurrent.futures import ThreadPoolExecutor
import time

import fleet
import peer_discovery as discovery
from peer_signals import IFACE, IDS, TAG as OBS, addr, validate

TAG = 'FM-time-v1'
SOURCES = {2: (), 1: (2,), 3: (2,1)}
STRATA = {2: 8, 1: 12}


def schedules():
    return [f'/system scheduler set [find where name={OBS}-{name} and comment={OBS}] start-time=startup'
            for name in ('send','read')]


def set_clock(epoch, offset, previous):
    if (type(offset)!=int or abs(offset)>14*3600 or type(epoch)!=int or
            type(previous)!=int or not 0<previous<epoch):
        raise ValueError('Запрещён перевод назад или неизвестно смещение')
    stamp=datetime.fromtimestamp(epoch, timezone(timedelta(seconds=offset)))
    return f'/system clock set date={stamp:%Y-%m-%d} time={stamp:%H:%M:%S}'


def rules(n):
    validate(n)
    # Каждый следующий фильтр ставится перед предыдущим. Блокировать
    # UDP/123 вне разрешённых пар до включения локального сервера.
    items=[]
    if n in STRATA:
        items.append('protocol=udp dst-port=123 action=drop')
    for other in IDS:
        if n in SOURCES[other]:
            items.append(f'in-interface={IFACE} src-address={addr(other)} dst-address={addr(n)} '
                         'protocol=udp dst-port=123 action=accept')
        if other in SOURCES[n]:
            items.append(f'in-interface={IFACE} src-address={addr(other)} dst-address={addr(n)} '
                         'protocol=udp src-port=123 connection-state=established action=accept')
    return [f'/ip firewall filter add chain=input {item} '
            f'place-before=[:pick [/ip firewall filter find where !dynamic] 0] comment={TAG}'
            for item in items]


def configure(n):
    validate(n)
    cmds = [f'/system ntp client servers add address={addr(p)} min-poll=4 max-poll=7 iburst=yes'
            for p in SOURCES[n]]
    if n in STRATA:
        cmds.append('/system ntp server set enabled=yes use-local-clock=yes '
                    f'local-clock-stratum={STRATA[n]}')
    cmds.append('/system ntp client set enabled=yes')
    return cmds


def rollback(n, dates):
    """Только для проверенного исходного состояния с пустым отключённым NTP."""
    import re
    validate(n)
    if len(dates)!=2 or not all(re.fullmatch(r'\d{4}-\d{2}-\d{2}', v) for v in dates):
        raise ValueError('Нужны исходные даты')
    cmds=[]
    if n in STRATA:
        cmds.append('/system ntp server set enabled=no use-local-clock=no local-clock-stratum=5')
    cmds.append('/system ntp client set enabled=no')
    cmds.extend(f'/system ntp client servers remove [find where address={addr(p)}]'
                for p in SOURCES[n])
    cmds.append(f'/ip firewall filter remove [find where comment={TAG}]')
    cmds.extend(f'/system scheduler set [find where name={OBS}-{name} and comment={OBS}] '
                f'start-date={date} start-time=00:00:00'
                for name,date in zip(('send','read'),dates))
    return cmds


def status(base,rows):
    import clock_status
    active={r['id']:r for r in rows if r['role']=='mesh' and not r.get('staged')}
    if set(active)!=set(IDS):
        raise ValueError('Нужен состав 01–03')
    def one(n):
        query='; '.join([':put [/system routerboard get serial-number]',
            ':put [/system resource get board-name]', ':put [:tonsec [:timestamp]]',
            ':put [/system ntp client get status]', ':put [/system ntp client get synced-server]',
            ':put [/system ntp client get synced-stratum]',
            f'/system scheduler print count-only where comment={OBS} and !disabled and start-time=startup',
            clock_status.query(), ':put "END"'])
        before=time.time()
        raw=discovery._request(base,n,query)
        after=time.time()
        if not raw:
            return dict(state='unreachable',ok=False)
        serial,board,epoch,state,source,stratum,jobs,flags,end=raw.strip().splitlines()
        election=clock_status.parse(flags,n)
        if (end!='END' or board not in fleet.PROFILES[active[n]['model']][0] or
                not fleet.registry(base,rows,serial,n)):
            raise ValueError('Не совпадает плата')
        candidates=IDS if election else SOURCES[n]
        peer=next((p for p in candidates if p!=n and source==addr(p)),None)
        ok=(state=='using-local-clock' if n==2 else state=='synchronized' and peer is not None)
        return dict(election=election or {},state=state if state in ('stopped','waiting','synchronized','using-local-clock',
                    'started','using-ntp','unsynchronized') else 'unknown',source_node=peer,
                    stratum=int(stratum) if stratum.isdigit() else None,startup=int(jobs),
                    offset_s=round(int(epoch)/1e9-(before+after)/2,3),
                    uncertainty_s=round((after-before)/2,3),ok=ok and jobs=='2')
    with ThreadPoolExecutor(3) as pool:
        nodes=dict(zip(IDS,pool.map(one,IDS)))
    choice=clock_status.review(nodes)
    return dict(nodes=nodes,election=choice,expected_sources=all(v['ok'] for v in nodes.values()))
