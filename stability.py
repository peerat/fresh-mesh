"""Итоги непрерывного ping -D с отметками синтетической нагрузки."""
import argparse
import json
import math
import re
from pathlib import Path
from statistics import median

import peer_payload
from ping_report import measure


def latency(values):
    if not values:
        return None
    ordered = sorted(values)
    return dict(count=len(values), median=round(median(values), 3),
                p95=ordered[math.ceil(.95*len(values))-1], maximum=ordered[-1])


def report(log, sessions):
    summary = measure(log)
    samples = re.findall(r'^\[([0-9.]+)\] .*?icmp_seq=(\d+).*?time=([0-9.]+) ms',log,re.M)
    if len(samples) != summary['received'] + summary['duplicates']:
        raise ValueError('Неполный набор значений RTT')
    intervals = []
    rates = {n:[] for n in [1,2,3]}
    for row in sessions:
        begin, end = row['start'], row['end']
        if (row['node'] not in rates or not begin < end
                or (intervals and intervals[-1][1] > begin)):
            raise ValueError('Неверное окно нагрузки')
        intervals.append((begin,end))
        rates[row['node']].append(peer_payload.rate(row['bytes'],row['nanos']))
    times = [float(t) for t,_,_ in samples]
    busy, idle = [], []
    for t,_,rtt in samples:
        active = any(begin <= float(t) <= end for begin,end in intervals)
        (busy if active else idle).append(float(rtt))
    return dict(duration=round(max(times)-min(times),2), sent=summary['sent'],
                lost=len(summary['lost']), duplicates=summary['duplicates'],
                longest_gap=round(max((b-a for a,b in zip(times,times[1:])),default=0),3),
                loaded_ms=latency(busy), idle_ms=latency(idle),
                median_mbps={n:median(v) for n,v in rates.items() if v})


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    folder=parser.parse_args().directory
    sessions=[json.loads(line) for line in (folder/'http.jsonl').read_text().splitlines()]
    for node in (11,12,13):
        print(node,report((folder/f'{node}.log').read_text(),sessions))
