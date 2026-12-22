"""Пассивное наблюдение ETH5 на действующем WireGuard 01–03. Без управления."""
from peer_signals import IDS, IFACE, addr, validate

TAG = 'FM-edge-view-v1'
RESULT = TAG + '-result'


def aliases(n):
    validate(n)
    return tuple(addr(n,p) for p in IDS if n != p)


def rules(n):
    validate(n)
    prefix = f'chain=input in-interface={IFACE} protocol=icmp action=accept'
    lines = []
    for p in IDS:
        if p == n:
            continue
        for ip in aliases(n):
            lines.append(f'icmp-options=0:0 src-address={addr(p)} dst-address={ip} connection-state=established')
        for ip in aliases(p):
            lines.append(f'icmp-options=8:0 src-address={ip} dst-address={addr(n)} src-address-list={TAG}')
    return [f'/ip firewall filter add {prefix} {line} comment={TAG} '
            'place-before=[:pick [/ip firewall filter find where !dynamic] 0]' for line in lines]


def clear(name):
    return f'/ip firewall address-list remove [find where dynamic=yes and list={name}]'


def publish(n):
    validate(n)
    def allow(active):
        return '; '.join(f'/ip firewall address-list add list={TAG} address={aliases(p)[active]} timeout=6s'
                         for p in IDS if p!=n)
    return (f':local fmCarrier [/interface ethernet get ether5 running]; {clear(TAG)}; '
            f':if ($fmCarrier) do={{ {allow(1)} }} else={{ {allow(0)} }}')


def poll(n):
    down, up = aliases(n)
    lines = [':local fmCarrier [/interface ethernet get ether5 running]',
             ':local fmValid true', ':local fmCount 0', ':local fmTarget 1',
             ':local fmBits ""']
    for p in IDS:
        if p == n:
            lines.append(f':local fmLink{p} $fmCarrier')
        else:
            for label, source in [('Down',down),('Link',up)]:
                lines.append(f':local fm{label}{p} ([/ping address={addr(p)} src-address={source} '
                             f'interface={IFACE} count=1 interval=300ms] = 1)')
            lines.append(f':if ($fmDown{p} = $fmLink{p}) do={{ :set fmValid false }}')
        lines.append(f':if ($fmLink{p}) do={{ :set fmCount ($fmCount + 1); '
                     f':set fmTarget {p}; :set fmBits ($fmBits."1") }} else={{ :set fmBits ($fmBits."0") }}')
    lines += [':if ($fmCount > 1) do={ :set fmTarget 0 }',
              ':local fmOutput "incomplete"',
              ':if ($fmValid && ($fmCarrier = [/interface ethernet get ether5 running])) do={ '
              ':set fmOutput ([:tostr [/system resource get uptime]]."|".$fmBits."|".$fmTarget) }',
              clear(RESULT),
              f'/ip firewall address-list add list={RESULT} address={addr(n)} timeout=9s comment=$fmOutput']
    return '; '.join(lines)


def jobs(n):
    return [f'/system scheduler add name={TAG}-{name} start-time=startup interval={period}s '
            f'policy=read,write,test disabled=yes comment={TAG} on-event={{ {body} }}'
            for name,period,body in [('send',2,publish(n)),('read',5,poll(n))]]


def rollback():
    return [f'/system scheduler remove [find where comment={TAG}]',
            f'/ip firewall filter remove [find where comment={TAG}]',clear(TAG),clear(RESULT)]


def counters():
    # Оба старых задания сохранены выключенными при совместной публикации.
    from peer_signals import TAG as OBS
    from observe_batch import MARKER
    shared = (f'([:len [/system scheduler find where comment={TAG} and disabled=yes]] = 2) && '
              f'([:len [/system scheduler find where comment={OBS} and !disabled and '
              f'start-time=startup and on-event~"{MARKER}"]] = 2)')
    def counts(name):
        return '; '.join([f':put [/system scheduler get {name}-{job} run-count]' for job in ('send','read')]+[
            f'/system scheduler print count-only where comment={name} and !disabled and start-time=startup'])
    return f':if ({shared}) do={{ {counts(OBS)} }} else={{ {counts(TAG)} }}'


def query(n):
    validate(n)
    return '; '.join([':put [/system routerboard get serial-number]', ':put [/system resource get board-name]',
        ':put [/system resource get uptime]', ':put [/interface ethernet get ether5 running]',
        counters(),
        f'/ip firewall filter print count-only where comment={TAG} and !disabled',
        f':foreach i in=[/ip firewall address-list find where list={RESULT} and dynamic=yes and address={addr(n)}] do={{ :put [/ip firewall address-list get $i comment] }}',
        ':put "END"'])
