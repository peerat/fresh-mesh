"""FM-ack-v1. Диагностика состояния служб, без команд переключения."""
from edge_wire import aliases, clear, RESULT as CARRIER
from peer_signals import IDS, IFACE, TAG as OBS, addr, validate

TAG = 'FM-ack-v1'
RESULT = TAG+'-result'
BITS = ('000','100','010','001')


def rules(n):
    validate(n)
    # Only alias -> alias. Base addresses remain dedicated to WDS, NTP and ETH5.
    head = f'/ip firewall filter add chain=input in-interface={IFACE} protocol=icmp action=accept '
    tail = f' comment={TAG} place-before=[:pick [/ip firewall filter find where chain=input and action=drop and in-interface=fm-observe and comment=FM-observe-v1] 0]'
    rules = []
    for index in range(12):
        size = 128+index*64
        rules.append(f'icmp-options=8:0 dst-address={aliases(n)[0]} src-address-list={TAG}-q{index} '
                     f'packet-size={size}-{size+63}')
    for peer in IDS:
        if peer != n:
            for ip in aliases(n):
                rules.append(f'icmp-options=0:0 src-address={aliases(peer)[0]} dst-address={ip} '
                             'connection-state=established')
    return [head+line+tail for line in rules]


def context(n):
    validate(n)
    parts = [':local fmNow [/system resource get uptime]', ':local fmRoot 0',
             ':local fmVector "?"', ':local fmIndex -1']
    for tag,field in ((OBS+'-result','fmRoot'),(CARRIER,'fmVector')):
        value = '[:tonum [:pick $fmText ($fmSep + 1) ($fmSep + 2)]]' if field=='fmRoot' else '[:pick $fmText ($fmSep + 1) ($fmSep + 4)]'
        parts.append('{ :local fmRow [/ip firewall address-list find where dynamic=yes and '
                     f'list={tag} and address={addr(n)}]; '
                     ':if ([:len $fmRow] = 1) do={ :local fmText [/ip firewall address-list get $fmRow comment]; '
                     ':local fmSep [:find $fmText "|"]; :if ([:typeof $fmSep] = "num") do={ '
                     ':local fmAge ($fmNow - [:totime [:pick $fmText 0 $fmSep]]); '
                     ':if (($fmAge >= 0s) && ($fmAge <= 9s)) do={ :set '+field+' '+value+' } } } }')
    parts.extend(f':if ($fmVector = "{bits}") do={{ :set fmIndex {i} }}' for i,bits in enumerate(BITS))
    parts += [':local fmCode -1',
              ':if (($fmRoot > 0) && ($fmRoot <= 3) && ($fmIndex >= 0)) do={ '
              ':set fmCode ((($fmRoot - 1) * 4) + $fmIndex) }']
    return '; '.join(parts)


def local_state(n):
    validate(n)
    # 0 = both disabled, 1 = expected role enabled, -1 = mismatch/unknown
    return ('{ :set fmState -1; :local fmDh [:len [/ip dhcp-server find where !disabled]]; '
            ':local fmOpen [:len [/interface mesh port find where interface=ether5 and !disabled]]; '
            ':if (($fmCode >= 0) && ([:len [/interface mesh port find where interface=ether5]] = 1) && '
            '([:len [/interface mesh port find where interface=ether5 and mesh=field-l2 and comment=FM-eth5]] = 1) && '
            '([:len [/interface bridge port find where interface=ether5]] = 0) && '
            f'([/interface ethernet get ether5 running] = ($fmIndex = {n}))) do={{ '
            ':if (($fmDh = 0) && ($fmOpen = 0)) do={ :set fmState 0 }; '
            f':if (($fmDh = 1) && ($fmOpen = 0) && ($fmIndex = 0) && ($fmRoot = {n}) && '
            '([:len [/ip dhcp-server find where name=field-dhcp and interface=field-l2 and !disabled]] = 1)) '
            'do={ :set fmState 1 }; '
            f':if (($fmDh = 0) && ($fmOpen = 1) && ($fmIndex = {n})) do={{ :set fmState 1 }} }} }}')


def clear_signals():
    return (':foreach fmOld in=[/ip firewall address-list find where dynamic=yes and list~"^FM-ack-v1-q"] '
            'do={ /ip firewall address-list remove $fmOld }')


def signal(n):
    validate(n)
    lines = [clear_signals()]
    for peer in IDS:
        if peer == n:
            continue
        for state, source in enumerate(aliases(peer)):
            lines.append(f':if ($fmState = {state}) do={{ /ip firewall address-list add '
                         f'list=("{TAG}-q".$fmCode) address={source} timeout=26s }}')
    return '; '.join(lines)


def publish(n):
    return '; '.join([context(n), ':local fmState -1', local_state(n), signal(n)])


def poll(n, *, announce=False):
    lines = [context(n),':local fmState -1',local_state(n),':local fmInitial $fmState',
             ':local fmOutput "incomplete"',':local fmSeen ""']
    if announce:
        lines.append(signal(n))
    body = [':local fmSize (128 + ($fmCode * 64))']
    for peer in IDS:
        if peer==n:
            body.append(':set fmSeen ($fmSeen.$fmState)')
            continue
        for state, source in enumerate(aliases(n)):
            body.append(f':local fmR{peer}{state} ([/ping address={aliases(peer)[0]} src-address={source} '
                        f'interface={IFACE} size=$fmSize count=1 interval=300ms] = 1)')
        body.append(f':if ($fmR{peer}0 = $fmR{peer}1) do={{ :set fmSeen ($fmSeen."?") }} else={{ '
                    f':if ($fmR{peer}1) do={{ :set fmSeen ($fmSeen."1") }} else={{ :set fmSeen ($fmSeen."0") }} }}')
    body += [local_state(n),':if (($fmInitial = $fmState) && ([:typeof [:find $fmSeen "?"]] != "num")) do={ '
             ':set fmOutput ([:tostr $fmNow]."|".$fmRoot."|".$fmVector."|".$fmSeen) }']
    lines += [':if ($fmState >= 0) do={ '+'; '.join(body)+' }',clear(RESULT),
              f'/ip firewall address-list add list={RESULT} address={addr(n)} timeout=28s comment=$fmOutput']
    return '; '.join(lines)


def jobs(n):
    return [f'/system scheduler add name={TAG}-round start-time=startup interval=19s '
            f'policy=read,write,test disabled=yes comment={TAG} on-event={{ {poll(n,announce=True)} }}']


def rollback():
    return [f'/system scheduler remove [find where comment={TAG}]',
            f'/ip firewall filter remove [find where comment={TAG}]',
            clear_signals(),clear(RESULT)]


def query(n):
    validate(n)
    return '; '.join([':put [/system routerboard get serial-number]', ':put [/system resource get board-name]',
        ':put [/system resource get uptime]', ':put [/interface ethernet get ether5 running]',
        '/ip dhcp-server print count-only where !disabled',
        '/interface mesh port print count-only where interface=ether5 and !disabled',
        f':put [/system scheduler get {TAG}-round run-count]',
        f'/system scheduler print count-only where comment={TAG} and !disabled and start-time=startup',
        f'/ip firewall filter print count-only where comment={TAG} and !disabled',
        f':foreach i in=[/ip firewall address-list find where list={RESULT} and dynamic=yes and address={addr(n)}] do={{ :put [/ip firewall address-list get $i comment] }}',
        ':put "END"'])
