"""Перерывы ответа соседей при одном отключении 01, по ping -D клиента."""
from pathlib import Path
import re
import sys

from ping_report import measure


def events(log):
    counts = measure(log)
    replies = [(float(t),int(seq)) for t,seq in re.findall(
        r'^\[([0-9.]+)\] .*?icmp_seq=(\d+).*?time[=<]', log, re.M)]
    if any(y[0] < x[0] for x,y in zip(replies,replies[1:])):
        raise ValueError('Изменились часы измерителя')
    return replies, counts


def analyze(logs):
    series = {n:events(logs[n]) for n in (1,2,3)}
    ref = series[1][0]
    windows = [(a,b) for (a,_),(b,_) in zip(ref,ref[1:]) if b-a > 5]
    if len(windows)!=1:
        raise ValueError('Нужен один перерыв на 01 дольше 5 с и подтверждённый возврат')
    left,right=windows[0]
    result = {}
    for n in (2,3):
        rows,counts=series[n]
        inside = [t for t,_ in rows if left < t < right]
        if rows[0][0] >= left or rows[-1][0] <= right:
            raise ValueError('Серия не охватывает всё испытание')
        gaps = [(x,y) for (x,_),(y,_) in zip(rows,rows[1:])]
        groups = {'before':[], 'during':[], 'after':[]}
        for x,y in gaps:
            phase='before' if y<=left else ('after' if x>=right else 'during')
            groups[phase].append(round(y-x,3))
        result[n]=dict(replies_while_01_silent=len(inside),duplicates=counts['duplicates'],
                       missing=len(counts['lost']),sent=counts['sent'],
                       max_gap_s={key:max(values,default=None) for key,values in groups.items()})
    return dict(root_silence_s=round(right-left,3),nodes=result)


if __name__=='__main__':
    folder=Path(sys.argv[1])
    print(analyze({n:(folder/f'1{n}.log').read_text() for n in (1,2,3)}))


def segment(log):
    """Отдельный непрерывный участок наблюдения, без склейки через паузы."""
    rows, counts = events(log)
    gaps = [(round(b-a, 3), i, j) for (a,i),(b,j) in zip(rows, rows[1:])]
    largest = max(gaps, default=(None,None,None))
    return dict(sent=counts['sent'], received=counts['received'],
                lost=len(counts['lost']), duplicates=counts['duplicates'],
                first=rows[0][0], last=rows[-1][0],
                max_interval_s=largest[0], boundary=largest[1:])
