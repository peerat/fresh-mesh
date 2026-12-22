"""Проверка двух последовательных результатов FM-observe-v1 без записи."""
from concurrent.futures import ThreadPoolExecutor
import re
import time

import fleet
import peer_discovery as d
from peer_signals import IDS, TAG, addr


def seconds(value):
    match = re.fullmatch(r'(?:(\d+)w)?(?:(\d+)d)?(\d+):([0-5]\d):([0-5]\d)',value)
    if not match:
        raise ValueError('Неверный uptime')
    return sum(int(v or 0)*s for v,s in zip(match.groups(),(604800,86400,3600,60,1)))


def parse(n, data):
    lines=data.strip().splitlines()
    if len(lines) not in (5,6) or lines[-1]!='END':
        raise ValueError('Неполный ответ')
    uptime,send,poll,count=lines[:4]
    result=dict(uptime=seconds(uptime),send=int(send),poll=int(poll),jobs=int(count))
    if len(lines)==5 or lines[4]=='incomplete':
        return dict(result,state='missing' if len(lines)==5 else 'incomplete')
    stamp,root,parent,raw=lines[4].split('|')
    matrix=list(map(int,raw.split(';')))
    if len(matrix)!=9 or any(matrix[i]!=0 for i in (0,4,8)):
        raise ValueError('Формат графа')
    edges=[]
    for a,b in ((1,2),(1,3),(2,3)):
        w=matrix[3*(a-1)+b-1]
        if w!=matrix[3*(b-1)+a-1] or w not in (100,1000000):
            raise ValueError('Несогласованная матрица')
        if w==100:
            edges.append((a,b,'wds',w))
    group,=d.plan(set(IDS),edges)
    if int(root)!=group['root'] or int(parent)!=(group['parents'][n] or 0):
        raise ValueError('Неверный путь')
    age=result['uptime']-seconds(stamp)
    return dict(result,state='ok' if 0<=age<=9 else 'stale',age=age,
                root=int(root),parent=int(parent) or None,edges=[e[:2] for e in edges])


def read(base,rows,n):
    cmd=d.query()+'; :put "OBS"; '+ '; '.join([
        ':put [/system resource get uptime]',
        *[f':put [/system scheduler get {TAG}-{job} run-count]' for job in ('send','read')],
        f'/system scheduler print count-only where comment={TAG} and !disabled',
        f':foreach i in=[/ip firewall address-list find where list={TAG}-result and dynamic=yes and address={addr(n)}] do={{ :put [/ip firewall address-list get $i comment] }}',
        ':put "END"'])
    raw=d._request(base,n,cmd)
    if not raw:
        return dict(state='unreachable')
    before,_,after=raw.replace('\r','').partition('\nOBS\n')
    board=d.decode(before,n)
    row=next(r for r in rows if r['id']==n)
    if board['board'] not in fleet.PROFILES[row['model']][0] or not fleet.registry(base,rows,board['serial'],n):
        raise ValueError('Несовпадение платы')
    return parse(n,after)


def compare(first,last):
    nodes={}
    for n in IDS:
        a,b=first[n],last[n]
        changed=(a['state']=='ok' and b['state']=='ok' and a['jobs']==b['jobs']==2 and
                 all(a[k]<b[k] for k in ('send','poll','uptime')) and
                 a['uptime']-a['age'] < b['uptime']-b['age'] and a['edges']==b['edges'])
        nodes[n]=dict(b,progress=changed,previous=a['state'])
    ok=all(v['progress'] and v['edges']==nodes[1]['edges'] for v in nodes.values())
    return dict(nodes=nodes,consistent=ok,applied=False)


def run(base,rows):
    if {r['id'] for r in rows if r['role']=='mesh' and not r.get('staged')}!=set(IDS):
        raise ValueError('Профиль только для 01–03')
    with ThreadPoolExecutor(3) as pool:
        def frame():
            return dict(zip(IDS,pool.map(lambda n:read(base,rows,n),IDS)))
        first=frame()
        time.sleep(7)
        return compare(first,frame())
