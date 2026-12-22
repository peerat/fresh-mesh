"""Наблюдение зарегистрированных WDS и Ethernet. Только чтение и расчёт."""
from concurrent.futures import ThreadPoolExecutor
from heapq import heappop, heappush
from statistics import median
import os
import re
import subprocess
import time

import fleet
from mesh_status import _mac
from peer_tree import converge


def query():
    return '; '.join([
        ':put [/system identity get name]', ':put [/system routerboard get serial-number]',
        ':put [/system resource get board-name]', ':put [/interface wireless get wlan1 mac-address]',
        ':put [/interface mesh get field-l2 mac-address]',
        *[f'/interface mesh port print count-only where mesh=field-l2 and interface=ether{i} and !inactive and !disabled and active-port-type=ethernet-bridge' for i in (1,2)],
        '/interface mesh port print count-only where mesh=field-l2 and active-port-type=WDS and !inactive and !disabled',
        ':foreach r in=[/interface wireless registration-table find where interface=wlan1 and wds=yes] do={ :put ("W|".[/interface wireless registration-table get $r mac-address]."|".[/interface wireless registration-table get $r signal-strength]."|".[/interface wireless registration-table get $r signal-to-noise]."|".[/interface wireless registration-table get $r tx-ccq]."|".[/interface wireless registration-table get $r uptime]) }',
        ':put "FDB"',
        '/interface mesh fdb print terse without-paging where mesh=field-l2 and active=yes and (on-interface=ether1 or on-interface=ether2)',
        ':put "end"'])


def decode(raw, n):
    lines = [line.strip() for line in raw.splitlines() if line.strip()]
    if (len(lines)<10 or lines[0]!=f'FIELD-{n:02}' or lines[-1]!='end' or
            not re.fullmatch('[A-Z0-9]{4,32}',lines[1]) or
            any(x not in ('0','1') for x in lines[5:7]) or not lines[7].isdigit()):
        raise ValueError('Неполный снимок')
    split = lines.index('FDB',8)
    radio = {}
    for line in lines[8:split]:
        tag, addr, signal, snr, ccq, age = line.split('|')
        if tag!='W' or _mac(addr) in radio:
            raise ValueError('Повтор соседа')
        m = re.fullmatch(r'(-?\d+)dBm(?:@.*)?',signal)
        signal = int(m[1]) if m else None
        snr = int(snr) if snr.isdigit() else None
        ccq = int(ccq) if ccq.isdigit() else None
        stamp = re.fullmatch(r'(?:(\d+)w)?(?:(\d+)d)?(\d+):(\d\d):(\d\d)',age)
        if not stamp:
            raise ValueError('Неизвестный возраст регистрации')
        seconds = sum(int(v or 0)*factor for v,factor in zip(stamp.groups(),(604800,86400,3600,60,1)))
        radio[addr]=(signal,snr,ccq,seconds)
    wired = {f'ether{i}':set() for i in (1,2) if lines[i+4]=='1'}
    for line in lines[split+1:-1]:
        fields = dict(re.findall(r'([a-z-]+)=([^ ]+)',line))
        if fields.get('mesh')!='field-l2' or fields.get('on-interface') not in ('ether1','ether2'):
            raise ValueError('Неизвестная строка FDB')
        if fields['on-interface'] in wired:
            wired[fields['on-interface']].add(_mac(fields['mac-address']))
    return dict(serial=lines[1],board=lines[2],wlan=_mac(lines[3]),mesh=_mac(lines[4]),
                active_wds=int(lines[7]),radio=radio,wired=wired)


def read(base,n):
    raw = _request(base,n,query())
    return decode(raw,n) if raw is not None else None


def _request(base,n,command,*,timeout=9):
    d = fleet.private_dir(base)/f'field{n:02}'
    files = [d/name for name in ('ssh.conf','known_hosts','pass')]
    if d.is_symlink() or not all(path.is_file() and not path.is_symlink() for path in files):
        return None
    if any(path.stat().st_uid!=os.geteuid() or path.stat().st_mode & 0o022 for path in files):
        return None
    cmd=['ssh','-T','-n','-x','-S','none','-F','ssh.conf','-oStrictHostKeyChecking=yes',
         '-oUpdateHostKeys=no','-oClearAllForwardings=yes','-oForwardAgent=no',
         '-oConnectTimeout=5',f'-oHostName=10.77.33.{10+n}',f'field{n:02}-direct',command]
    try:
        result=subprocess.run(cmd,cwd=d,capture_output=True,timeout=timeout,
                              env=dict(os.environ,SSH_ASKPASS_REQUIRE='force',
                                       SSH_ASKPASS=str(d/'pass'),FIELD_USER='admin'))
    except subprocess.TimeoutExpired:
        return None
    if result.returncode:
        return None
    return result.stdout.decode()


def watch(base,rows,rounds=3,updates=1):
    for nodes, frames in windows(base,rows,rounds,updates):
        yield infer(nodes,frames)


def windows(base,rows,rounds=3,updates=1):
    if not 3<=rounds<=15 or not 1<=updates<=60:
        raise ValueError('Нужно 3–15 срезов и 1–60 расчётов')
    roster={r['id']:r for r in rows if r['role']=='mesh' and not r.get('staged')}
    if not roster:
        raise ValueError('Пустой состав')
    frames=[]
    with ThreadPoolExecutor(min(len(roster),8)) as pool:
        for i in range(rounds+updates-1):
            if i:
                time.sleep(2)
            start=time.monotonic()
            jobs={n:pool.submit(read,base,n) for n in roster}
            frame={}
            for n,job in jobs.items():
                item=job.result()
                if item is not None:
                    if (item['board'] not in fleet.PROFILES[roster[n]['model']][0] or
                            not fleet.registry(base,rows,item['serial'],n)):
                        raise ValueError('Привязка платы изменилась')
                    frame[n]=item
            if time.monotonic()-start>12:
                raise ValueError('Слишком большой разброс времени опроса')
            frames.append(frame)
            if len(frames)==rounds:
                yield set(roster),tuple(frames)
                frames.pop(0)


def cost(values):
    if any(s is None or q is None or c is None or not -120<=s<0 or not 0<=q<=120 or
           not 0<=c<=100 for s,q,c,_ in values):
        return None
    signal,snr,ccq = [round(median(v[i] for v in values)) for i in range(3)]
    return 100+(100-ccq)+3*max(0,25-snr)+2*max(0,-65-signal)


def infer(roster, frames):
    if len(frames)<3 or not roster or any(not set(f)<=roster for f in frames):
        raise ValueError('Проверьте состав и число срезов')
    owners={'wlan':{},'mesh':{}}
    bindings={}
    for frame in frames:
        for n,row in frame.items():
            identity=tuple(row[k] for k in ('serial','wlan','mesh'))
            if bindings.setdefault(n,identity)!=identity:
                raise ValueError('Изменилась плата или MAC')
            for key,index in owners.items():
                if index.setdefault(row[key],n)!=n:
                    raise ValueError('Неоднозначный MAC')
    live=set.intersection(set(roster),*(set(f) for f in frames))
    radio,ether={},{}
    unknown=set()
    ambiguous=set()
    for frame in frames:
        for n,r in frame.items():
            for mac,metrics in r['radio'].items():
                other=owners['wlan'].get(mac)
                if other is None:
                    unknown.add((n,mac))
                elif other==n:
                    raise ValueError('Собственная регистрация')
                else:
                    radio.setdefault((n,other),[]).append(metrics)
            wired_seen={}
            for port,addresses in r['wired'].items():
                peers={owners['mesh'][m] for m in addresses if m in owners['mesh']}-{n}
                if len(peers)>1:
                    ambiguous.add((n,port))
                elif peers:
                    wired_seen.setdefault(peers.pop(),[]).append(port)
            for other,ports in wired_seen.items():
                if len(ports)>1:
                    ambiguous.update((n,p) for p in ports)
                else:
                    ether.setdefault((n,other),[]).append(ports[0])
    links=[]
    excluded=[]
    for kind, observations in [('wds',radio),('ethernet',ether)]:
        for a,b in sorted({tuple(sorted(pair)) for pair in observations}):
            u,v=observations.get((a,b),[]),observations.get((b,a),[])
            reason=None
            if not u or not v:
                reason='one_way'
            elif a not in live or b not in live or len(u)!=len(frames) or len(v)!=len(frames):
                reason='unstable'
            elif kind=='wds':
                costs=[cost(u),cost(v)]
                if None in costs:
                    reason='metrics'
                elif any(x[3]>y[3] for values in (u,v) for x,y in zip(values,values[1:])):
                    reason='reconnected'
                else:
                    metric=max(costs)
            elif len(set(u))!=1 or len(set(v))!=1 or (a,u[0]) in ambiguous or (b,v[0]) in ambiguous:
                reason='ambiguous'
            else:
                metric=10
            if reason:
                excluded.append([a,b,kind,reason])
            else:
                links.append((a,b,kind,metric))
    return dict(samples=len(frames),missing=sorted(roster-live),unknown=len(unknown),
                ambiguous_ports=sorted(ambiguous),excluded=excluded,
                active_wds={n:frames[-1][n]['active_wds'] for n in sorted(live)},
                model=plan(live,links),applied=False)


def distances(graph, start, skip=None):
    dist={start:0}
    queue=[(0,start)]
    while queue:
        d,n=heappop(queue)
        if d!=dist[n]:
            continue
        for p,w in graph[n].items():
            if p==skip or (min(n,p),max(n,p))==skip:
                continue
            if p not in dist or d+w<dist[p]:
                dist[p]=d+w
                heappush(queue,(d+w,p))
    return dist


def plan(nodes,links):
    """Минимизируем наибольшую стоимость до корня, затем сумму расстояний."""
    if any(type(n)!=int or not 1<=n<=89 for n in nodes):
        raise ValueError('Неверный ID')
    graph={n:{} for n in nodes}
    selected={}
    unique=set()
    for a,b,kind,w in sorted(links,key=lambda e:e[3]):
        if (type(a)!=int or type(b)!=int or a>=b or a not in graph or b not in graph
                or kind not in ('ethernet','wds') or type(w)!=int or w<1
                or (a,b,kind) in unique):
            raise ValueError('Недопустимая линия')
        unique.add((a,b,kind))
        if (a,b) not in selected:
            graph[a][b]=graph[b][a]=w
            selected[a,b]=(a,b,kind,w)
    parallel={(a,b) for a,b,k,w in links if selected[a,b][2]!=k}
    groups=[]
    remaining=set(nodes)
    while remaining:
        component=sorted(distances(graph,min(remaining)))
        remaining.difference_update(component)
        def score(n):
            costs=distances(graph,n)
            return max(costs.values()),sum(costs.values()),n
        radius,total,root=min(map(score,component))
        # Только приоритет в модели, физический Bridge ID не меняется.
        order={n:(0 if n==root else n) for n in component}
        edges=[(a,b,w) for a,b,k,w in selected.values() if a in order]
        tree=converge(order,edges)
        if max(tree['costs'].values())!=radius or sum(tree['costs'].values())!=total:
            raise RuntimeError('Ошибка расчёта расстояний')
        active={selected[pair] for pair in tree['forwarding']}
        cuts=[(a,b) for a,b,_,_ in sorted(active)
              if (a,b) not in parallel and b not in distances(graph,a,(a,b))]
        critical=[n for n in component if len(graph[n])>1 and
                  len(distances(graph,next(p for p in component if p!=n),n))<len(component)-1]
        groups.append(dict(nodes=component,root=root,radius=radius,total=total,parents=tree['parents'],
                           forwarding=sorted(active),alternate=sorted(
                               edge for edge in links if edge[0] in order and edge not in active),
                           no_bypass=cuts,critical_nodes=critical))
    return groups


def without(groups, down):
    nodes = {n for group in groups for n in group['nodes']}
    lost = set(down)
    if not lost<=nodes or len(lost)!=len(down) or any(type(n)!=int for n in down):
        raise ValueError('Укажите разные ID подтверждённых узлов')
    links = [edge for g in groups for edge in g['forwarding']+g['alternate']
             if not lost.intersection(edge[:2])]
    return dict(down=sorted(lost),model=plan(nodes-lost,links))


def optimize(data):
    """Пересчёт центра каждой компоненты для проверенных кадров peer-sim."""
    from peer import simulate
    result = simulate(data)
    for frame, observed in zip(data['frames'],result['frames']):
        seen = {(a,b):w for a,b,w in frame['seen']}
        pairs = observed['forwarding'] + observed['alternate']
        edges = [(a,b,'wds',max(seen[a,b],seen[b,a])) for a,b in pairs]
        observed['optimized'] = plan(set(observed['roots']),edges)
    return result
