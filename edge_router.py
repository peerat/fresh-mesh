"""Автономная пара RouterOS. Генератор, без отправки команд."""
import re

WG = "fresh-ctl"
NET = "10.77.34"
PORT = 51868
SIGNALS = {1: {3: "grant"}, 2: {4: "empty", 5: "link"}}
TAG = "FM-control"
EDGE = "FM-eth5"


def other(node):
    if type(node) is not int or node not in (1, 2):
        raise ValueError("Нужна плата 01 или 02")
    return 3 - node


def control(node):
    peer = other(node)
    lines = [
        f"/interface wireguard add name={WG} listen-port={PORT} comment={TAG}",
        f"/ip address add interface={WG} address={NET}.{node}/29 comment={TAG}",
    ]
    for suffix in SIGNALS[node]:
        lines.append(f"/ip address add interface={WG} address={NET}.{suffix}/32 comment={TAG}")
    lines.append(f"/ip firewall raw add chain=prerouting action=drop src-address={NET}.0/29 in-interface=!{WG} comment={TAG}")
    def rule(body):
        lines.append(f'/ip firewall filter add chain=field-in {body} comment={TAG} place-before=[find where comment="FIELD-{node:02}-established"]')
    rule(f"action=accept protocol=udp in-interface=field-l2 src-address=10.77.33.1{peer} dst-address=10.77.33.1{node} dst-port={PORT}")
    for suffix, signal in SIGNALS[peer].items():
        rule(f"action=add-src-to-address-list protocol=icmp icmp-options=8:0 in-interface={WG} src-address={NET}.{suffix} dst-address={NET}.{node} address-list=fm-{signal} address-list-timeout=4s")
    rule(f"action=accept protocol=icmp icmp-options=8:0 in-interface={WG} src-address={NET}.0/29 dst-address={NET}.{node}")
    rule(f"action=accept protocol=icmp icmp-options=0:0 in-interface={WG} src-address={NET}.{peer} dst-address={NET}.0/29")
    rule(f"action=drop in-interface={WG}")
    for direction in ("in", "out"):
        lines.append(f'/ip firewall filter add chain=field-fwd action=drop {direction}-interface={WG} comment={TAG} place-before=[find where comment="FIELD-{node:02}-return"]')
    return lines


def connect_peer(node, public):
    peer = other(node)
    if not re.fullmatch(r"[A-Za-z0-9+/]{43}=", public):
        raise ValueError("Формат ключа")
    allowed = ",".join(f"{NET}.{i}/32" for i in (peer, *SIGNALS[peer]))
    return [f'/interface wireguard peers add interface={WG} public-key="{public}" allowed-address={allowed} endpoint-address=10.77.33.1{peer} endpoint-port={PORT} persistent-keepalive=15s comment={TAG}']


def remove_control():
    return [
        f"/interface wireguard peers remove [find where interface={WG} and comment={TAG}]",
        f"/ip firewall filter remove [find where comment={TAG}]",
        f"/ip firewall raw remove [find where comment={TAG}]",
        f"/ip address remove [find where interface={WG} and comment={TAG}]",
        f"/interface wireguard remove [find where name={WG} and comment={TAG}]",
    ]


def pulse(node, suffix):
    if suffix not in SIGNALS[node]:
        raise ValueError("Неверный сигнал")
    return f"/ping address={NET}.{other(node)} src-address={NET}.{suffix} interface={WG} count=1 interval=300ms"


def stable(target, seconds):
    return (f':if ($fmGoal != "{target}") do={{ :set fmGoal "{target}"; :set fmSince $fmNow }}; '
            f':local fmReady (($fmNow - $fmSince) >= {seconds}s)')


def when(condition, yes, no=None):
    code = f':if ({condition}) do={{ {yes} }}'
    if no:
        code += f' else={{ {no} }}'
    return code


def switch(menu, ref, on):
    op = "enable" if on else "disable"
    test = f'[{menu} get ${ref} disabled]'
    return when(test if on else "(!" + test + ")", f'{menu} {op} ${ref}')


def refs(node):
    other(node)
    lines = [f':local fmGate [/interface mesh port find where interface=ether5 and mesh=field-l2 and comment={EDGE}]',
             when('[:len $fmGate] != 1', ':error "edge gate"')]
    if node == 1:
        lines += [':local fmGw [/ip address find where interface=field-l2 and comment=FIELD-01-gateway-primary and address=10.77.33.1/24]',
                  when('[:len $fmGw] != 1', ':error "gateway"'),
                  ':local fmDh [/ip dhcp-server find where interface=field-l2 and name=field-dhcp and comment=FIELD-01-dhcp-server]',
                  when('[:len $fmDh] != 1', ':error "edge dhcp"')]
    return '; '.join(lines)


CLOSE = switch('/interface mesh port', 'fmGate', False)
OPEN = switch('/interface mesh port', 'fmGate', True)
STOP = ':if (![/ip dhcp-server get $fmDh disabled]) do={ /ip dhcp-server disable $fmDh; /ip address disable $fmGw; /ip dns set allow-remote-requests=no }' 
START = ':if ([/ip dhcp-server get $fmDh disabled]) do={ /ip address enable $fmGw; /ip dns set allow-remote-requests=yes; /ip dhcp-server enable $fmDh }' 
RESET = ':set fmGoal "closed"; :set fmSince $fmNow'
SAFE = '([:len [/ip dhcp-server find where !disabled]] = 0)'
ISOLATED = ('([:len [/interface mesh port find where interface=ether5 and !disabled]] = 0)'
            ' && ([:len [/interface bridge port find where interface=ether5]] = 0)')


def send(node, suffix):
    return f':local fmSent [{pulse(node,suffix)}]'


def counter(signal):
    return f'[/ip firewall filter get [find where comment={TAG} and address-list=fm-{signal} and !disabled] packets]'


def track(signal, var):
    # Используем монотонный прирост счётчика пакетов, а не наличие IP в списке.
    return '; '.join([
        f':local fmValue{var} {counter(signal)}',
        when(f'($fmValue{var} > $fmPrev{var}) && (!$fmGap)', f':set fmAt{var} $fmNow'),
        when(f'($fmValue{var} < $fmPrev{var}) || $fmGap', f':set fmAt{var} 0s'),
        f':set fmPrev{var} $fmValue{var}',
        f':local fm{var} (($fmAt{var} > 0s) && (($fmNow - $fmAt{var}) < 4s))',
    ])


def primary():
    neutral = '; '.join([CLOSE, STOP, RESET])
    # Режим внешнего стыка на 01 возможен только после подтверждения закрытия 02.
    direct = '; '.join([STOP, stable("first", 10),
                        when(f'$fmReady && {SAFE} && [/interface ethernet get ether5 running]', OPEN, CLOSE)])
    local = '; '.join([CLOSE, stable("local", 10),
                       when(f'$fmReady && {ISOLATED} && (![/interface ethernet get ether5 running])', START, STOP)])
    grant = '; '.join([STOP, CLOSE, stable("second", 2),
                       when(f'$fmReady && {SAFE} && {ISOLATED} && (![/interface ethernet get ether5 running])', send(1, 3))])
    return when('$fmDown && (!$fmUp)', when('$fmLink', direct, local),
                when('$fmUp && (!$fmDown) && (!$fmLink)', grant, neutral))


def secondary():
    down = '; '.join([CLOSE, RESET, when(f'{ISOLATED} && {SAFE} && (![/interface ethernet get ether5 running])', send(2, 4))])
    up = '; '.join([send(2, 5), stable("second", 2),
                    when(f'$fmReady && $fmGrant && {SAFE} && [/interface ethernet get ether5 running]', OPEN, CLOSE)])
    return when('$fmLink', up, down)


def bounded(node, seconds=25, *, handoff=False):
    """Один ограниченный по uptime запуск на RouterOS, без постоянного scheduler."""
    other(node)
    if type(seconds) is not int or not 15 <= seconds <= 45:
        raise ValueError("Интервал испытания 15–45 секунд")
    if type(handoff) is not bool or (handoff and seconds != 25):
        raise ValueError("У опыта со сменой линка свой предел времени")
    if handoff:
        seconds = 360
    variables = [('empty', 'Down'), ('link', 'Up')] if node == 1 else [('grant', 'Grant')]
    end = CLOSE + ('; ' + STOP if node == 1 else '')
    init = [refs(node), ':local fmNow [/system resource get uptime]', ':local fmLast $fmNow',
            f':local fmEnd ($fmNow + {seconds}s)', ':local fmSince $fmNow', ':local fmGoal "closed"']
    loop = [':set fmNow [/system resource get uptime]', ':local fmGap (($fmNow - $fmLast) > 3s)',
            ':set fmLast $fmNow', ':local fmLink [/interface ethernet get ether5 running]']
    for signal, var in variables:
        init += [f':local fmPrev{var} {counter(signal)}', f':local fmAt{var} 0s']
        loop.append(track(signal, var))
    if handoff:
        # Укоротить, но никогда не продлевать испытание. Внешний кабель на 02.
        init.append(':local fmSeen false')
        up = '$fmUp' if node == 1 else '$fmLink'
        down = '($fmDown && (!$fmUp))' if node == 1 else '(!$fmLink)'
        loop += [
            when(up + ' && (!$fmSeen)',
                 ':set fmSeen true; ' + when('($fmNow + 150s) < $fmEnd', ':set fmEnd ($fmNow + 150s)')),
            when('$fmSeen && ' + down + ' && (($fmNow + 32s) < $fmEnd)',
                 ':set fmEnd ($fmNow + 32s)'),
        ]
    loop += [when('$fmGap', end + '; ' + RESET, primary() if node == 1 else secondary()), ':delay 1s']
    run = ':while ([/system resource get uptime] < $fmEnd) do={ ' + '; '.join(loop) + ' }'
    init += [f':do {{ {run} }} on-error={{ {end}; :error "edge stopped" }}', end]
    code = '; '.join(init)
    # Не дублируем команды в разных ветвях RouterOS. Функции получают ID явно.
    for label, command, args in [('fmClose', CLOSE, ['fmGate']), ('fmStop', STOP, ['fmDh', 'fmGw'])]:
        if command in code:
            call = '$' + label + ' ' + ' '.join(v+'=$'+v for v in args)
            code = ':local ' + label + ' do={ ' + command + ' }; ' + code.replace(command, call)
    return code


def trial(node, *, handoff=False):
    from edge_lab import prepare
    from edge_auto import rollback
    prep = prepare(node)
    prep.append(f'/interface mesh port add interface=ether5 mesh=field-l2 disabled=yes path-cost=10 comment={EDGE}')
    restore = [f'/interface mesh port remove [find where mesh=field-l2 and interface=ether5 and comment={EDGE} and disabled=yes]']
    restore += rollback(node)
    return prep, bounded(node, handoff=handoff), restore


# Отсутствие членства в mesh/bridge ещё не означает, что WAN работает.
RETURN_CHECKS = {
    "ether5": ("/interface ethernet", "name=ether5 and !disabled", 1),
    "slave": ("/interface", "name=ether5 and slave=yes", 0),
    "mesh": ("/interface mesh port", "interface=ether5", 0),
    "bridge": ("/interface bridge port", "interface=ether5", 0),
    "invalid_filter": ("/ip firewall filter", "invalid=yes", 0),
    "invalid_nat": ("/ip firewall nat", "invalid=yes", 0),
    "masquerade": ("/ip firewall nat", "chain=srcnat and action=masquerade and out-interface=ether5 and !disabled and !invalid", 1),
    "dhcp_client": ("/ip dhcp-client", "interface=ether5 and !disabled", 1),
    "tunnel": ("/interface wireguard", "name=fresh-ctl", 0),
    "temporary_filter": ("/ip firewall filter", "comment=FM-control", 0),
    "temporary_raw": ("/ip firewall raw", "comment=FM-control", 0),
    "floating": ("/system history", "floating-undo=yes", 0),
}


def return_query():
    return "; ".join(f"{menu} print count-only where {where}"
                     for menu, where, _ in RETURN_CHECKS.values())


def return_issues(lines):
    if len(lines) != len(RETURN_CHECKS) or any(not re.fullmatch(r"[0-9]+", s) for s in lines):
        raise ValueError("Неполная проверка возврата ETH5")
    return {key: int(value) for (key, (_, _, expected)), value in zip(RETURN_CHECKS.items(), lines)
            if int(value) != expected}
