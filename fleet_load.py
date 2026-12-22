"""Одно SSH-подключение на плату и окно замеров с шагом в секунду."""
from concurrent.futures import ThreadPoolExecutor
import statistics
import time

import fleet
import peer_discovery as discovery
from peer_signals import IDS


def query(count):
    if type(count)!=int or not 10<=count<=120:
        raise ValueError('От 10 до 120 отсчётов')
    return (':put [/system routerboard get serial-number]; :put [/system resource get board-name]; '
            f':for a from=1 to={count} do={{:put ([/system resource get cpu-load]."|".'
            '[:len [/ip dhcp-server find where !disabled]]."|".[:len [/system script job find]]); '
            ':delay 1s}; :put "END"')


def summarize(lines,count):
    if len(lines)!=count+1 or lines[-1]!='END':
        raise ValueError('Неполная серия')
    rows=[]
    for line in lines[:-1]:
        fields=line.split('|')
        if len(fields)!=3 or not all(v.isascii() and v.isdigit() for v in fields):
            raise ValueError('Неверный отсчёт')
        cpu,dhcp,jobs=map(int,fields)
        if cpu>100:
            raise ValueError('Неверная нагрузка')
        rows.append((cpu,dhcp,jobs))
    cpu,dhcp,jobs=zip(*rows)
    return dict(mean_pct=round(statistics.mean(cpu),2),median_pct=statistics.median(cpu),
                max_pct=max(cpu),saturated=cpu.count(100),jobs_max=max(jobs),
                dhcp_min=min(dhcp),dhcp_max=max(dhcp),
                dhcp_changes=sum(a!=b for a,b in zip(dhcp,dhcp[1:])))


def run(base,rows,count):
    command=query(count)
    roster={r['id']:r for r in rows if r['role']=='mesh' and not r.get('staged')}
    if set(roster)!=set(IDS):
        raise ValueError('Нужна действующая тройка')
    def one(n):
        start=time.monotonic()
        raw=discovery._request(base,n,command,timeout=count*2+15)
        elapsed=round(time.monotonic()-start,1)
        if not raw:
            return dict(state='unreachable')
        try:
            serial,model,*lines=raw.strip().splitlines()
            if model not in fleet.PROFILES[roster[n]['model']][0] or not fleet.registry(base,rows,serial,n):
                return dict(state='wrong-board')
            return dict(state='ok',elapsed_s=elapsed,**summarize(lines,count))
        except ValueError:
            return dict(state='invalid')
    with ThreadPoolExecutor(3) as pool:
        nodes=dict(zip(IDS,pool.map(one,IDS)))
    return dict(count=count,nodes=nodes,complete=all(x['state']=='ok' for x in nodes.values()),applied=False)
