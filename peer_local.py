"""Разовый расчёт на RouterOS. По SSH передаются только целые числа и фиксированный код."""
from concurrent.futures import ThreadPoolExecutor
import re
import time

import peer_discovery as discovery

LIMIT = 10
INF = 1000000

# Плоская матрица, индексы в порядке возрастания ID. Сохраняем исходные
# стоимости для выбора первого перехода после расчёта всех расстояний.
CALC = """
:local fmDist $fmLinks;
:for k from=0 to=$fmLast do={
 :for i from=0 to=$fmLast do={
  :for j from=0 to=$fmLast do={
   :local ij ($i * $fmSize + $j);
   :local via (($fmDist->($i * $fmSize + $k)) + ($fmDist->($k * $fmSize + $j)));
   :if ($via < ($fmDist->$ij)) do={ :set ($fmDist->$ij) $via }
  }
 }
};
:local fmRadius 1000000;
:local fmTotal 1000000;
:local fmRoot 0;
:for i from=0 to=$fmLast do={
 :local fmMax 0;
 :local fmSum 0;
 :for j from=0 to=$fmLast do={
  :local fmCost ($fmDist->($i * $fmSize + $j));
  :set fmSum ($fmSum + $fmCost);
  :if ($fmCost > $fmMax) do={ :set fmMax $fmCost }
 };
 :if (($fmMax < $fmRadius) || (($fmMax = $fmRadius) && ($fmSum < $fmTotal))) do={
  :set fmRoot $i; :set fmRadius $fmMax; :set fmTotal $fmSum
 }
};
:local fmParent 0;
:local fmBest 1000000;
:for j from=0 to=$fmLast do={
 :local fmVia (($fmLinks->($fmSelf * $fmSize + $j)) + ($fmDist->($j * $fmSize + $fmRoot)));
 :if (($fmSelf != $fmRoot) && ($j != $fmSelf) && ($fmVia < $fmBest)) do={
  :set fmBest $fmVia; :set fmParent ($fmIds->$j)
 }
};
:put ("FM|".($fmIds->$fmRoot)."|".$fmParent."|".$fmRadius."|".$fmTotal)
"""


def command(nodes, links, n):
    if not 2 <= len(nodes) <= LIMIT or type(n) != int or n not in nodes or any(
            type(i) != int or not 1 <= i <= 89 for i in nodes):
        raise ValueError('Проверьте состав')
    ids = sorted(nodes)
    size = len(ids)
    matrix = [0 if a == b else INF for a in ids for b in ids]
    for a,b,kind,w in links:
        if (any(type(v) != int for v in (a,b,w)) or a not in nodes or b not in nodes
                or a >= b or kind not in ('wds','ethernet') or not 1 <= w <= 1000):
            raise ValueError('Проверьте линию')
        i,j = ids.index(a),ids.index(b)
        matrix[i*size+j] = matrix[j*size+i] = min(matrix[i*size+j],w)
    def array(values):
        return '{' + ';'.join(map(str,values)) + '}'
    head = (f':local fmIds {array(ids)}; :local fmLinks {array(matrix)}; '
            f':local fmSize {size}; :local fmLast {size-1}; :local fmSelf {ids.index(n)}; ')
    return '{ ' + head + ' '.join(CALC.split()) + ' }'


def checked(nodes, frames):
    snapshot = discovery.infer(nodes,frames)
    if len(snapshot['model']) != 1 or any(snapshot[k] for k in
            ('missing','unknown','ambiguous_ports','excluded')):
        raise ValueError('Нет устойчивого связного графа')
    group, = snapshot['model']
    return group, sorted(group['forwarding'] + group['alternate'])


def calculate(base, nodes, links, n):
    raw = discovery._request(base,n,command(nodes,links,n)+'; '+discovery.query())
    if not raw:
        raise ValueError('Нет ответа платы')
    answer, _, body = raw.strip().partition('\n')
    if not re.fullmatch(r'FM(?:\|[0-9]{1,7}){4}',answer.strip()):
        raise ValueError('Неполный ответ RouterOS')
    return tuple(map(int,answer.split('|')[1:])), discovery.decode(body,n)


def run(base, rows):
    if not 2 <= sum(r['role']=='mesh' and not r.get('staged') for r in rows) <= LIMIT:
        raise ValueError('Пилот для 2–10 активных плат')
    nodes, frames = next(discovery.windows(base,rows))
    group, links = checked(nodes,frames)
    total = group['total']
    start = time.monotonic()
    with ThreadPoolExecutor(min(len(nodes),8)) as pool:
        jobs = {n:pool.submit(calculate,base,nodes,links,n) for n in sorted(nodes)}
        results = {n:j.result() for n,j in jobs.items()}
    if time.monotonic()-start > 12:
        raise ValueError('Ответы устарели')
    final = {n:item for n,(_,item) in results.items()}
    checked(nodes, (*frames,final))
    updated,_ = checked(nodes, (*frames[1:],final))
    if updated['parents'] != group['parents']:
        raise ValueError('За время расчёта изменилось дерево')
    if any(final[n]['wired'] != frames[-1][n]['wired'] or
           final[n]['active_wds'] != frames[-1][n]['active_wds'] for n in nodes):
        raise ValueError('Транспорт изменился')
    media = {(a,b):kind for a,b,kind,_ in group['forwarding']}
    decisions = {}
    for n,(answer,_) in results.items():
        if answer != (group['root'],group['parents'][n] or 0,group['radius'],total):
            raise ValueError('Решение платы расходится с моделью')
        root,parent,radius,_ = answer
        decisions[n] = dict(root=root,parent=parent or None,
                            medium=media[tuple(sorted((n,parent)))] if parent else None)
    return dict(decisions=decisions,radius=radius,total=total,links=links,applied=False)
