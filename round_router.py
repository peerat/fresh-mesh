"""RouterOS 7.25.3, временный исполнитель для проводного стенда fresh mesh."""
import re

WG = 'fmtrial'
TAG = 'FMtrial'
PORT = 43982
NET = '198.19.42'
CONTROL = NET+'.0/24'
MEMBERS = (1,2,3)


def addr(node, phase=0):
    if node not in MEMBERS or phase not in (0,1,2,3):
        raise ValueError('Неизвестный адрес стенда')
    return f'{NET}.{node+64*phase}'


def underlay(node):
    addr(node)
    anchor = f'FIELD-{node:02}-forward' if node != 3 else 'FIELD-03-no-routing'
    items = [f'/interface wireguard add name={WG} listen-port={PORT} comment={TAG}',
             f'/ip firewall raw add chain=prerouting action=drop src-address={CONTROL} in-interface=!{WG} comment={TAG}']
    for side in ('in','out'):
        items.append(f'/ip firewall filter add chain=forward {side}-interface={WG} action=drop '
                     f'place-before=[find where comment="{anchor}"] comment={TAG}')
    def rule(text):
        items.append(f'/ip firewall filter add chain=field-in {text} '
                     f'place-before=[find where comment="FIELD-{node:02}-established"] comment={TAG}')
    for peer in MEMBERS:
        if peer != node:
            rule(f'action=accept protocol=udp in-interface=field-l2 src-address=10.77.33.1{peer} '
                 f'dst-address=10.77.33.1{node} dst-port={PORT}')
    for typ in (8,0):
        rule(f'action=accept protocol=icmp icmp-options={typ}:0 in-interface={WG} '
             f'src-address={CONTROL} dst-address={CONTROL}')
    rule(f'action=drop in-interface={WG}')
    items.append(f'/ip address add interface={WG} address={addr(node)}/24 comment=0s')
    for phase in (1,2,3):
        items.append(f'/ip address add interface={WG} address={addr(node,phase)}/32 '
                     f'comment={TAG}{phase} disabled=yes')
    return items


def peers(node, public):
    if set(public) != set(MEMBERS) or node not in MEMBERS or len(set(public.values())) != len(MEMBERS):
        raise ValueError('Неверный набор ключей')
    result = []
    for other in MEMBERS:
        if not re.fullmatch('[A-Za-z0-9+/]{43}=',public[other]):
            raise ValueError('Неверный открытый ключ')
        if other == node:
            continue
        allowed = ','.join(f'{addr(other,i)}/32' for i in range(4))
        result.append(f'/interface wireguard peers add interface={WG} public-key="{public[other]}" '
                      f'allowed-address={allowed} endpoint-address=10.77.33.1{other} '
                      f'endpoint-port={PORT} comment={TAG}')
    return result


def ping(node, peer, phase):
    return (f'/ping address={addr(peer,phase)} src-address={addr(node)} '
            f'interface={WG} count=1 interval=250ms')


def executor(plan, node):
    if plan.ids != set(MEMBERS) or node not in MEMBERS or plan.home != 2462:
        raise ValueError('Исполнитель рассчитан на 01–03 с домашним каналом 11')
    marker = f'[/ip address find where interface={WG} and address="{addr(node)}/24"]'
    stamp = f'[:totime [/ip address get {marker} comment]]'
    var = '$fmStamp'
    close = f'/ip address set {marker} comment=1s'
    refs = [f'[/ip address find where interface={WG} and comment={TAG}{p}]' for p in (1,2,3)]
    ready, vote, active = refs
    def all_up(p):
        return ' && '.join(f'([{ping(node,j,p)}] = 1)' for j in MEMBERS if j != node)
    def off(ref):
        return f':if (![/ip address get {ref} disabled]) do={{ /ip address disable {ref} }}'
    rollback = '; '.join([close,
        f':if ([/interface wireless get wlan1 frequency] = "{plan.target}") do={{ /interface wireless set wlan1 frequency={plan.home} }}',
        *[off(ref) for ref in reversed(refs)]])
    safe = ('([/interface ethernet get ether1 running] = true) && '
            '([/interface ethernet get ether5 running] = false) && '
            '([/interface wireless registration-table print count-only where wds=no] = 0) && '
            '([/interface mesh port print count-only where interface=ether5 and disabled=no] = 0) && '
            '([/interface wireless get wlan1 tx-power-mode] = "default") && '
            '([/interface wireless get wlan1 channel-width] = "20mhz") && '
            '([/interface wireless get wlan1 frequency-mode] = "regulatory-domain") && '
            '([/interface wireless get wlan1 country] = "united states")')
    if node == 1:
        safe += ' && ([/interface ethernet get ether4 running] = true)'
    init = f':local fmNow [/system resource get uptime]; :local fmStamp {stamp}'
    guard = '; '.join([init,
        f':if ([:typeof {var}] != "time") do={{ {rollback}; :return false }}',
        f':if (({var} = 1s) && ([/interface wireless get wlan1 frequency] = "{plan.home}") && '
        f'([/ip address print count-only where interface={WG} and disabled=no] = 1)) do={{ :return false }}',
        f':if (({var} = 0s) && ([/interface wireless get wlan1 frequency] = "{plan.home}")) do={{ :return false }}',
        f':if (({var} <= 1s) || ($fmNow < {var}) || (($fmNow - {var}) >= {plan.ttl}s) || (!({safe}))) do={{ {rollback} }}'])
    worker = '; '.join([init,
        f':if ([:typeof {var}] != "time") do={{ :return false }}',
        f':if (({var} <= 1s) || ($fmNow < {var}) || (($fmNow - {var}) >= {plan.ttl}s)) do={{ :return false }}',
        f':if ([/system script job print count-only where script=fmtrial-work] > 1) do={{ :return false }}',
        f':if (!({safe})) do={{ {close}; :return false }}',
        f':if (![/ip address get {active} disabled]) do={{ :if (!({all_up(2)})) do={{ {close} }}; '
        f':if ((($fmNow - {var}) >= {plan.prepare}s) && (!({all_up(3)}))) do={{ {close} }}; :return false }}',
        f':if (($fmNow - {var}) >= {plan.prepare}s) do={{ {close}; :return false }}',
        f':if ([/interface wireless get wlan1 frequency] != "{plan.home}") do={{ {close}; :return false }}',
        f':if ([/ip address get {ready} disabled]) do={{ /ip address enable {ready}; :return false }}',
        f':if ([/ip address get {vote} disabled]) do={{ :if ({all_up(1)}) do={{ /ip address enable {vote} }}; :return false }}',
        f':if (({all_up(2)}) && ({stamp} = {var}) && (([/system resource get uptime] - {var}) < {plan.prepare}s) && ({safe})) do={{ /interface wireless set wlan1 frequency={plan.target}; /ip address enable {active} }}'])
    start = rollback
    scripts = {'boot':start, 'guard':guard, 'work':worker}
    commands = [f'/system scheduler add name=fmtrial-{name} start-time={start_time} '
                f'interval={interval} policy=read,write,test comment={plan.digest} on-event={{ {scripts[name]} }}'
                for name,interval,start_time in [('boot','0s','startup'),('guard','1s','00:00:00'),('work','2s','00:00:00')]]
    arm = (f'{{ {init}; :if (([:typeof {var}] != "time") || ({var} != 0s)) do={{ :error "closed" }}; '
           f'/ip address set {marker} comment=[:tostr [/system resource get uptime]] }}')
    return scripts, commands, arm
