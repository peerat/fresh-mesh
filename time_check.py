"""Проверка расхождения часов с учётом длительности запросов SSH."""
import itertools
import math
import subprocess
import time

import mesh_time

LIMIT = 2.0


def host_synced():
    try:
        result = subprocess.run(['timedatectl','show','-p','NTPSynchronized','--value'],
                                timeout=3,capture_output=True)
    except (OSError,subprocess.TimeoutExpired):
        return False
    return result.returncode==0 and result.stdout.strip()==b'yes'


def assess(nodes, trusted):
    if set(nodes)!=set(mesh_time.IDS) or any('offset_s' not in r for r in nodes.values()):
        return dict(state='incomplete',host_reference=trusted)
    samples = []
    for n in mesh_time.IDS:
        offset=nodes[n]['offset_s']
        error=nodes[n]['uncertainty_s']
        if not math.isfinite(offset) or not math.isfinite(error) or error<0:
            raise ValueError('Неверный интервал измерения')
        # Оба поля округлены до миллисекунд.
        samples.append((offset,error+0.001))
    def bounds(pairs):
        lower=upper=0
        for (a,x),(b,y) in pairs:
            lower=max(lower,abs(a-b)-x-y)
            upper=max(upper,abs(a-b)+x+y)
        return [math.floor(lower*1000)/1000,math.ceil(upper*1000)/1000]
    peer=bounds(itertools.combinations(samples,2))
    host=bounds((s,(0,0)) for s in samples) if trusted else None
    limits=[peer,host] if trusted else [peer]
    state=('divergent' if any(low>LIMIT for low,_ in limits) else
           'uncertain' if any(high>LIMIT for _,high in limits) else 'ok')
    return dict(state=state,limit_s=LIMIT,host_reference=trusted,
                max_peer_difference_s=peer,max_host_difference_s=host)


def status(base,rows):
    trusted=host_synced()
    start=time.time()-time.monotonic()
    report=mesh_time.status(base,rows)
    if abs(time.time()-time.monotonic()-start)>0.01:
        report['clock_check']=dict(state='host_clock_changed')
    else:
        report['clock_check']=assess(report['nodes'],trusted and host_synced())
    report['healthy']=report['expected_sources'] and report['clock_check']['state']=='ok'
    return report
