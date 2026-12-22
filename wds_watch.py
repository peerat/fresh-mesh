"""Наблюдение со стороны 01 за прямым путём до 03, без изменения настроек."""
import re


def query(radio, mesh):
    for mac in (radio,mesh):
        if (not re.fullmatch(r'(?:[A-F0-9]{2}:){5}[A-F0-9]{2}',mac)
                or int(mac[:2],16)&1 or mac=='00:00:00:00:00:00'):
            raise ValueError('Неверная привязка MAC')
    fdb = f'/interface mesh fdb print count-only where mesh=field-l2 and active=yes and mac-address={mesh} and on-interface='
    return '; '.join([
        f'/interface wireless registration-table print count-only where interface=wlan1 and mac-address={radio} and wds=yes',
        '/interface mesh port print count-only where mesh=field-l2 and interface=fresh-wds03 and active-port-type=WDS and !inactive and !disabled',
        fdb+'fresh-wds03', fdb+'ether1',
        f'/ip arp print count-only where interface=field-l2 and address=10.77.33.13 and mac-address={mesh} and complete=yes',
        ':put [/system resource get cpu-load]'])


def decode(raw):
    parts = raw.split()
    if len(parts)!=6 or any(x not in ('0','1') for x in parts[:5]) or not parts[5].isdigit() or int(parts[5])>100:
        raise ValueError('Неполный или неоднозначный ответ')
    return dict(zip(('radio','port','direct','ether1','arp'),[x=='1' for x in parts[:5]]),cpu=int(parts[5]))


def classify(state, replies):
    """Доступность управления и прямой ветви оцениваются отдельно."""
    first, second, third = replies
    if first is None or second is None:
        return 'control_missing'
    if state is None:
        return 'unknown'
    if state['direct'] and state['ether1']:
        return 'ambiguous'
    if third is not None and state['ether1']:
        return 'via_ether1'
    if not state['radio']:
        return 'radio_down' if third is None else 'other_path'
    if not state['port']:
        return 'port_inactive' if third is None else 'other_path'
    if not state['direct']:
        return 'no_direct_fdb' if third is None else 'other_path'
    if third is None:
        return 'no_reply' if state['arp'] else 'arp_unconfirmed'
    return 'direct_candidate'


def review(rows):
    """Все отметки времени относятся к опросу на ноутбуке, точность ограничена периодом."""
    from math import isfinite
    from path_review import metrics
    from collections import Counter
    counts = Counter()
    changes = []
    replies = [[],[],[]]
    previous = last = None
    streak = 0
    restored = []
    incident = None
    for row in rows:
        t, at, state, times = (row[k] for k in ('t','at','state','ms'))
        if (any(type(x) not in (float,int) or not isfinite(x) for x in (t,at))
                or not 0 <= t <= at or len(times)!=3 or (last is not None and t<=last)):
            raise ValueError('Некорректные время или измерения')
        if state is not None and any(type(state[k]) is not bool for k in ('radio','port','direct','ether1','arp')):
            raise ValueError('Нет полного состояния')
        if any(x is not None and (type(x) not in (int,float) or not isfinite(x) or x < 0)
               for x in times):
            raise ValueError('Недопустимая задержка')
        times = [None if x is None or x>1000 else x for x in times]
        for history,value in zip(replies,times):
            history.append(value)
        gap = (last is not None and t-last>3) or at-t>1
        label = 'unknown' if gap else classify(state,times)
        if label in ('unknown','ambiguous','control_missing'):
            if incident is not None:
                incident['interrupted'] = True
                restored.append(incident)
                incident = None
            streak = 0
        else:
            if label!='direct_candidate':
                streak = 0
                if incident is None:
                    incident = dict(start=t, interrupted=False)
                incident.pop('first_direct',None)
            else:
                streak += 1
            if incident is not None:
                for key in ('radio','port','direct','arp'):
                    if state[key]:
                        incident.setdefault(key,t)
                if times[2] is not None:
                    incident.setdefault('first_reply',at)
                if streak==1:
                    incident['first_direct']=at
                if streak>=2:
                    incident['confirmed']=at
                    restored.append(incident)
                    incident=None
        if label!=previous:
            changes.append(dict(t=t,status=label))
        counts[label]+=1
        previous,last=label,t
    if last is None:
        raise ValueError('Пустой журнал')
    if incident is not None:
        restored.append(incident)
    return dict(samples=sum(counts.values()), counts=dict(counts), changes=changes,
                incidents=restored, direct_confirmed=streak>=2,
                nodes={f'{n:02}':metrics(x) for n,x in enumerate(replies,1)})


def capture(stream, read_state, echo, *, count=60, period=2):
    """Адаптеры владельца проверяют плату, порт и адреса. Журнал не содержит MAC."""
    from concurrent.futures import ThreadPoolExecutor
    from time import monotonic, sleep
    import json
    import subprocess
    if type(count) is not int or not 1<=count<=1800 or period!=2:
        raise ValueError('Некорректная длительность сеанса')
    start = monotonic()
    with ThreadPoolExecutor(3) as pool:
        for i in range(count):
            sleep(max(0,start+period*i-monotonic()))
            t = monotonic()-start
            try:
                state = decode(read_state())
            except (ValueError,TimeoutError,subprocess.TimeoutExpired):
                state = None
            at = monotonic()-start
            times = list(pool.map(echo,(1,2,3)))
            print(json.dumps(dict(t=round(t,3),at=round(at,3),state=state,ms=times),
                             allow_nan=False), file=stream,flush=True)
            if monotonic()-start>period*i+4:
                break
