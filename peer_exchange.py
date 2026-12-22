"""Временный обмен ICMP между платами без ретрансляции через SSH."""
from concurrent.futures import ThreadPoolExecutor
import re
import time

import peer_discovery as discovery

COUNT = 24


def launch(nodes, node):
    if (type(node) != int or node not in nodes or not 2 <= len(nodes) <= 10 or
            any(type(i) != int or not 1 <= i <= 89 for i in nodes)):
        raise ValueError('Неверный состав пилота')
    interval = min(150,5000//(len(nodes)-1)//COUNT)
    probes = [
        f'/ping address=10.77.33.{10+p} src-address=10.77.33.{10+node} '
        f'interface=field-l2 count={COUNT} interval={interval}ms'
        for p in sorted(nodes) if p != node]
    return '{ :local fmJob [:execute { :delay 4s; ' + '; '.join(probes) + ' }]; :put ("FM|".$fmJob) }'


def sample(job,node):
    if type(node)!=int or not 1<=node<=89:
        raise ValueError("ID")
    if not re.fullmatch(r'\*[0-9A-F]+',job):
        raise ValueError('Неверный номер задания')
    return (':foreach j in=[/system script job find] do={ :if ([:tostr $j]="' + job +
            '") do={ :put "BUSY" } }; '
            f':foreach i in=[/ip firewall connection find where protocol=icmp and src-address=10.77.33.{10+node}] do={{ '
            ':put ("IC|".[/ip firewall connection get $i src-address]."|".'
            '[/ip firewall connection get $i dst-address]."|".'
            '[/ip firewall connection get $i orig-packets]."|".'
            '[/ip firewall connection get $i repl-packets]) }; :put "END"')


def parse(raw, nodes, node):
    peers = {f'10.77.33.{10+i}':i for i in nodes}
    lines = (raw or '').strip().splitlines()
    if not lines or lines[-1] != 'END' or 'BUSY' in lines:
        raise ValueError('Нет завершённого снимка')
    totals = {i:None for i in nodes if i != node}
    for line in lines[:-1]:
        tag,src,dst,tx,rx = line.split('|')
        if tag!='IC' or not tx.isdecimal() or not rx.isdecimal():
            raise ValueError('Неверный ответ')
        if peers.get(src)==node and peers.get(dst) in totals:
            if totals[peers[dst]] is not None:
                raise ValueError('Неоднозначные счётчики')
            totals[peers[dst]] = [int(tx),int(rx)]
    return totals


def run(base, rows):
    roster = {r['id'] for r in rows if r['role']=='mesh' and not r.get('staged')}
    commands = {i:launch(roster,i) for i in roster}
    if not commands:
        raise ValueError('Нет участников')
    nodes,frames = next(discovery.windows(base,rows))
    if nodes != roster or any(set(f)!=nodes for f in frames):
        raise ValueError('Неполный состав')
    status = discovery.infer(nodes,frames)
    with ThreadPoolExecutor(len(nodes)) as pool:
        def batch(cmd):
            jobs = {n:pool.submit(discovery._request,base,n,c) for n,c in cmd.items()}
            return {n:j.result() for n,j in jobs.items()}
        baseline = batch({n:sample('*0',n) for n in nodes})
        if any(any(parse(raw,nodes,n).values()) for n,raw in baseline.items()):
            raise ValueError('Есть посторонние измерения между узлами')
        start = time.monotonic()
        replies = batch(commands)
        queries = {}
        for n,reply in replies.items():
            match = re.fullmatch(r'FM\|(\*[0-9A-F]+)',(reply or '').strip())
            if not match:
                raise ValueError('Не подтверждён запуск')
            queries[n] = sample(match[1],n)
        # Пауза без SSH. Первые записи должны ещё присутствовать в conntrack.
        elapsed = time.monotonic()-start
        if elapsed >= 4:
            raise ValueError('Слишком долгий запуск')
        time.sleep(10.5 - elapsed)
        raw = batch(queries)
        results = {n:parse(raw[n],nodes,n) for n in sorted(nodes)}
    return dict(sent_replied=results,scope="icmp",discovery_warnings=[
                    k for k in ('unknown','ambiguous_ports','excluded') if status[k]],
                complete=all(pair==[COUNT,COUNT] for r in results.values() for pair in r.values()),
                applied=False)
