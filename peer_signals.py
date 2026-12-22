"""Пилот обмена признаками WDS на 01–03. Генератор без применения."""
import base64
import itertools

from mesh_status import _mac
from peer_local import CALC

IDS = (1,2,3)
IFACE = 'fm-observe'
TAG = 'FM-observe-v1'
NETWORK = '198.19.43.0/24'
PORT = 43983


def validate(n):
    if type(n) is not int or n not in IDS:
        raise ValueError('Только 01–03')


def addr(n, peer=None):
    validate(n)
    if peer is not None:
        validate(peer)
        if n == peer:
            raise ValueError('Петля')
    return f'198.19.43.{10*n+(peer or 0)}'


def observations(n, radios):
    validate(n)
    if (set(radios)!=set(IDS) or any(type(k)!=int for k in radios)
            or len({_mac(m) for m in radios.values()})!=len(IDS)):
        raise ValueError('Неоднозначный состав')
    return {p:('([:len [/interface wireless registration-table find where '
               f'interface=wlan1 and wds=yes and mac-address={radios[p]}]] = 1)')
            for p in IDS if p!=n}


def inspect(n, radios):
    return '{ ' + '; '.join(f':put ("W|{p}|".{flag})'
                            for p,flag in observations(n,radios).items()) + ' }'


def _first(table, body):
    add = f'/ip firewall {table} add {body} comment={TAG}'
    return ('{ :local fmFirst [/ip firewall '+table+' find where !dynamic]; '
            ':if ([:len $fmFirst] = 0) do={ '+add+' } else={ '+add+
            ' place-before=[:pick $fmFirst 0] } }')


def prepare(n):
    validate(n)
    # До выдачи адресов изолируем новый интерфейс, включая established.
    lines = [f'/interface wireguard add name={IFACE} listen-port={PORT} disabled=yes comment={TAG}']
    for side in ('src','dst'):
        lines.append(_first('raw', f'chain=prerouting in-interface=!{IFACE} '
                            f'{side}-address={NETWORK} action=drop'))
    def rule(chain, body):
        lines.append(_first('filter',f'chain={chain} {body}'))
    for side in ('in','out'):
        rule('forward',f'{side}-interface={IFACE} action=drop')
    rule('input',f'in-interface={IFACE} action=drop')
    for p in IDS:
        if p==n:
            continue
        rule('input',f'in-interface=field-l2 protocol=udp dst-port={PORT} '
             f'src-address=10.77.33.{10+p} dst-address=10.77.33.{10+n} action=accept')
        rule('input',f'in-interface={IFACE} protocol=icmp icmp-options=8:0 '
             f'src-address={addr(p)} dst-address-list={TAG} action=accept')
    rule('input',f'in-interface={IFACE} protocol=icmp icmp-options=0:0 '
         f'dst-address={addr(n)} connection-state=established action=accept')
    for target in [None]+[p for p in IDS if p!=n]:
        prefix = 24 if target is None else 32
        lines.append(f'/ip address add interface={IFACE} address={addr(n,target)}/{prefix} comment={TAG}')
    return lines


def peers(n, keys):
    validate(n)
    if (set(keys)!=set(IDS) or any(type(i)!=int for i in keys)
            or len(set(keys.values()))!=3):
        raise ValueError('Состав ключей')
    for key in keys.values():
        raw = base64.b64decode(key,validate=True)
        if len(raw)!=32 or not any(raw) or base64.b64encode(raw).decode()!=key:
            raise ValueError('Формат ключа')
    lines = []
    for p in IDS:
        if p==n:
            continue
        targets = [None]+[j for j in IDS if j!=p]
        allowed = ','.join(addr(p,j)+'/32' for j in targets)
        lines.append(f'/interface wireguard peers add interface={IFACE} public-key="{keys[p]}" '
                     f'allowed-address={allowed} endpoint-address=10.77.33.{10+p} '
                     f'endpoint-port={PORT} persistent-keepalive=15s comment={TAG}')
    return lines


def publish(n, radios):
    # Динамический допуск исчезает после остановки опроса. Разрыв между
    # удалением и добавлением может дать пропуск, но не постоянный допуск.
    lines = []
    for p,flag in observations(n,radios).items():
        match = f'list={TAG} and address={addr(n,p)} and dynamic=yes'
        lines.append(f'/ip firewall address-list remove [find where {match}]')
        lines.append(f':if {flag} do={{ /ip firewall address-list add list={TAG} '
                     f'address={addr(n,p)} timeout=6s }}')
    return '; '.join(lines)


def trio_calc(n):
    """Центр тройки имеет две прямые взаимные связи. При равенстве берём младший ID."""
    validate(n)
    lines = [':local fmCenter 0']
    for root in reversed(IDS):
        a,b = ((root-1)*3+p-1 for p in IDS if p!=root)
        lines.append(f':if ((($fmLinks->{a}) = 100) && (($fmLinks->{b}) = 100)) do={{ :set fmCenter {root} }}')
    lines.extend([':local fmParent $fmCenter',
                  f':if ($fmCenter = {n}) do={{ :set fmParent 0 }}',
                  ':if ($fmCenter > 0) do={ :set fmObserved ([:tostr [/system resource get uptime]]."|".'
                  '$fmCenter."|".$fmParent."|".[:tostr $fmLinks]) } else={ :set fmObserved "incomplete" }'])
    return '; '.join(lines)


def poll(n, radios, *, trio=False):
    local = observations(n,radios)
    lines = [':local fmObserved "pending"',
             ':local fmIds {1;2;3}', ':local fmSize 3', ':local fmLast 2',
             f':local fmSelf {n-1}',
             ':local fmLinks {0;1000000;1000000;1000000;0;1000000;1000000;1000000;0}']
    for a,b in itertools.permutations(IDS,2):
        test = local[b] if a==n else (
            f'([/ping address={addr(a,b)} src-address={addr(n)} interface={IFACE} '
            'count=1 interval=300ms] = 1)')
        lines.append(f':local fmSeen{a}{b} {test}')
    for a,b in itertools.combinations(IDS,2):
        i,j = (a-1)*3+b-1,(b-1)*3+a-1
        lines.append(f':if ($fmSeen{a}{b} && $fmSeen{b}{a}) do={{ '
                     f':set ($fmLinks->{i}) 100; :set ($fmLinks->{j}) 100 }}')
    if trio:
        if IDS != (1,2,3):
            raise ValueError('Расчёт требует ровно три узла')
        lines.append(trio_calc(n))
    else:
        calc,sep,_ = CALC.rpartition(':put ')
        if not sep:
            raise ValueError('Не найден конец расчёта')
        lines.append(' '.join(calc.split()) + ' :if ($fmRadius < 1000000) do={ '
                     ':set fmObserved ([:tostr [/system resource get uptime]]."|".'
                     '($fmIds->$fmRoot)."|".$fmParent."|".[:tostr $fmLinks]) '
                     '} else={ :set fmObserved "incomplete" }')
    # Отдельная метка диагностики, ни одно правило не использует её для допуска.
    lines.extend([f'/ip firewall address-list remove [find where list={TAG}-result and dynamic=yes]',
                  f'/ip firewall address-list add list={TAG}-result address={addr(n)} '
                  'timeout=9s comment=$fmObserved'])
    return '; '.join(lines)


def jobs(n, radios):
    return [f'/system scheduler add name={TAG}-{name} interval={period}s start-time=startup '
            f'disabled=yes policy=read,write,test comment={TAG} on-event={{ {body} }}'
            for name,period,body in [('send',2,publish(n,radios)),('read',5,poll(n,radios))]]


def rollback():
    return [f'/system scheduler remove [find where comment={TAG}]',
            f'/interface wireguard disable [find where name={IFACE} and comment={TAG}]',
            f'/ip firewall address-list remove [find where list={TAG} and dynamic=yes]',
            f'/ip firewall address-list remove [find where list={TAG}-result and dynamic=yes]',
            f'/interface wireguard peers remove [find where interface={IFACE} and comment={TAG}]',
            f'/ip address remove [find where interface={IFACE} and comment={TAG}]',
            f'/ip firewall filter remove [find where comment={TAG}]',
            f'/ip firewall raw remove [find where comment={TAG}]',
            f'/interface wireguard remove [find where name={IFACE} and comment={TAG}]']
