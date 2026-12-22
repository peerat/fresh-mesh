"""Постоянная пара RB951Ui и hAP ac². Генератор RouterOS без доступа к сети."""
import edge_router as r
from edge_lab import prepare
from edge_auto import rollback

TICK = 'fresh-edge-v1'
GUARD = 'fresh-edge-guard-v1'
TAG = 'FM-live-v1'
POLICY = 'read,write,test,policy'
STOP = r.switch('/ip dhcp-server', 'fmDh', False)
START = r.switch('/ip dhcp-server', 'fmDh', True)


def emergency(node):
    # Не полагаться на успешную инициализацию локальных переменных при ошибке.
    ops = [f'/interface mesh port disable [find where interface=ether5 and mesh=field-l2 and comment={r.EDGE} and !disabled]']
    if node == 1:
        ops.append('/ip dhcp-server disable [find where name=field-dhcp and interface=field-l2 and comment=FIELD-01-dhcp-server and !disabled]')
    return '; '.join(':do { ' + op + ' } on-error={ :log error "FM isolation failure" }' for op in ops)


def watchdog(node):
    r.other(node)
    return '; '.join([
        ':global fmLiveBeat', ':global fmLiveReset', ':local fmNow [/system resource get uptime]',
        r.when('([:typeof $fmLiveBeat] != "time") || ($fmLiveBeat > $fmNow) || (($fmNow - $fmLiveBeat) > 5s)',
               ':set fmLiveReset true; ' + emergency(node))])


def compact_primary():
    """Кандидат для 01. Сначала изоляция, затем выдержка и повторная проверка."""
    return '; '.join([
        ':local fmNext "closed"',
        r.when('($fmAck = 1) && (!$fmGap)',
               r.when('$fmDown && (!$fmUp)',
                      r.when('$fmLink', ':set fmNext "first"', ':set fmNext "local"'),
                      r.when('$fmUp && (!$fmDown) && (!$fmLink)', ':set fmNext "second"'))),
        r.when('($fmNext = "first") || ($fmNext = "second")', STOP),
        r.when('$fmNext != "first"', r.CLOSE),
        r.when('$fmNext = "closed"', STOP + '; ' + r.RESET,
               '; '.join([
                   r.when('$fmGoal != $fmNext', ':set fmGoal $fmNext; :set fmSince $fmNow'),
                   ':local fmAge ($fmNow - $fmSince)',
                   r.when('$fmNext = "first"',
                          r.when(f'($fmAge >= 10s) && {r.SAFE} && [/interface ethernet get ether5 running]',
                                 r.OPEN, r.CLOSE),
                          r.when('$fmNext = "local"',
                                 r.when(f'($fmAge >= 10s) && {r.ISOLATED} && (![/interface ethernet get ether5 running])',
                                        START, STOP),
                                 r.when(f'($fmAge >= 2s) && {r.SAFE} && {r.ISOLATED} && (![/interface ethernet get ether5 running])',
                                        r.send(1, 3))))]))])


def tick(node, *, compact=False):
    if compact and node != 1:
        raise ValueError("Профиль только для 01")
    peer = r.other(node)
    signals = [('empty', 'Down'), ('link', 'Up')] if node == 1 else [('grant', 'Grant')]
    names = ['fmLiveBeat', 'fmLiveReset', 'fmGoal', 'fmSince', 'fmLastLink']
    for _, var in signals:
        names += ['fmPrev' + var, 'fmAt' + var]
    header = '; '.join(':global ' + name for name in names)
    overlap = r.when(f'[:len [/system script job find where script={TICK}]] > 1', ':return false')
    code = [
        r.refs(node),
        ':local fmNow [/system resource get uptime]',
        ':local fmLink [/interface ethernet get ether5 running]',
        ':local fmGap true',
        r.when('([:typeof $fmLiveBeat] = "time") && ($fmLiveReset = false)',
               ':set fmGap (($fmNow < $fmLiveBeat) || (($fmNow - $fmLiveBeat) > 3s) || ($fmLastLink != $fmLink))'),
        ':set fmLastLink $fmLink',
        r.when('([:len [/interface mesh port find where interface=ether5]] != 1) || '
               '([:len [/interface bridge port find where interface=ether5]] != 0) || '
               '([:len [/ip dhcp-relay find where !disabled]] != 0) || '
               '([:len [/ipv6 nd find where !disabled]] != 0) || '
               '([:len [/ipv6 dhcp-server find where !disabled]] != 0) || '
               '([:len [/system scheduler find where name=fresh-watch02 and !disabled]] != 0) || '
               '([:len [/ip dhcp-client find where interface=ether5 and !disabled]] != 0) || '
               '([:len [/ip firewall nat find where action=masquerade and !disabled]] != 0)',
               ':error "FM drift"'),
    ]
    # Любая смена линка или перерыв начинает отсчёт заново, без старых разрешений.
    for signal, var in signals:
        if compact:
            # При разрыве один снимок вместо двух. Устаревший счётчик не сравниваем.
            code.append(r.track(signal, var).replace(
                f':local fmValue{var} {r.counter(signal)};',
                f':local fmValue{var} {r.counter(signal)}; ' +
                r.when('$fmGap', f':set fmPrev{var} $fmValue{var}') + ';'))
            continue
        code += [r.when('$fmGap', f':set fmPrev{var} {r.counter(signal)}; :set fmAt{var} 0s'),
                 r.track(signal, var)]
    # Входящие подтверждения должны сопровождаться обратной доступностью peer.
    code += [f':local fmAck [/ping address={r.NET}.{peer} src-address={r.NET}.{node} interface={r.WG} count=1 interval=300ms]']
    neutral = r.CLOSE + '; ' + (STOP + '; ' if node == 1 else '') + r.RESET
    if node == 1:
        decision = r.primary().replace(r.STOP, STOP).replace(r.START, START)
    else:
        decision = r.secondary()
    code += [compact_primary() if compact else r.when('($fmAck != 1) || $fmGap', neutral, decision),
             ':set fmLiveReset false', ':set fmLiveBeat $fmNow']
    failure = ':set fmLiveReset true; ' + emergency(node) + '; :log error "FM control failure"'
    return f'{header}; {overlap}; :do {{ {"; ".join(code)} }} on-error={{ {failure} }}'


def scripts(node):
    lines = []
    for name, body in [(GUARD, watchdog(node)), (TICK, tick(node))]:
        lines += [f'/system script add name={name} comment={TAG} policy={POLICY} source={{ {body} }}',
                  f'/system scheduler add name={name} comment={TAG} disabled=yes interval=1s start-time=startup policy={POLICY} on-event="/system script run {name}"']
    return lines


def activate(node):
    r.other(node)
    lines = prepare(node)
    for suffix in ('wan-dhcp', 'wan-drop', 'return', 'out', 'no-offer'):
        lines.append(f'/ip firewall filter disable [find where comment=FIELD-{node:02}-{suffix}]')
    if node == 1:
        lines += [
            '/ip dhcp-server network remove [find where comment=FIELD-01-dhcp-network and address=10.77.33.0/24 and gateway=10.77.33.1]',
            '/ip dhcp-server network add address=10.77.33.0/24 comment=FIELD-01-dhcp-network dns-none=yes',
        ]
    lines.append(f'/interface mesh port add interface=ether5 mesh=field-l2 disabled=yes path-cost=10 comment={r.EDGE}')
    for name in (GUARD, TICK):
        lines.append(f'/system scheduler enable [find where name={name} and comment={TAG}]')
    return lines


def retire(node):
    r.other(node)
    lines = [f'/system scheduler disable [find where name={name} and comment={TAG}]' for name in (TICK, GUARD)]
    lines += [r.when(f'[:len [/system script job find where script={name}]] != 0', ':error "FM busy"') for name in (TICK, GUARD)]
    lines += [emergency(node)]
    return lines


def revert(node):
    """Только после retire на обеих платах, при пустых ETH5 и проверенной изоляции."""
    r.other(node)
    lines = [f'/interface mesh port remove [find where interface=ether5 and mesh=field-l2 and comment={r.EDGE} and disabled=yes]',
             r.when('[/interface get ether5 slave]', ':error "FM slave"')]
    if node == 1:
        lines.append('/ip dhcp-server network set [find where comment=FIELD-01-dhcp-network and address=10.77.33.0/24] gateway=10.77.33.1 dns-none=no dns-server=10.77.33.1')
    for suffix in ('wan-dhcp', 'wan-drop', 'return', 'out', 'no-offer'):
        lines.append(f'/ip firewall filter enable [find where comment=FIELD-{node:02}-{suffix}]')
    return lines + rollback(node) + remove_scripts() + r.remove_control()


def remove_scripts():
    return [f'/system {menu} remove [find where name={name} and comment={TAG}]'
            for menu in ('scheduler', 'script') for name in (TICK, GUARD)]


EXTRA = {
    'port': '/interface mesh port print count-only where comment=FM-eth5 and mesh=field-l2 and interface=ether5',
    'open': '/interface mesh port print count-only where comment=FM-eth5 and mesh=field-l2 and interface=ether5 and !disabled',
    'tasks': '/system scheduler print count-only where comment=FM-live-v1 and !disabled and run-count>0',
    'peer': '/interface wireguard peers print count-only where interface=fresh-ctl and !disabled',
    'invalid': '/ip firewall filter print count-only where invalid=yes and !disabled',
    'pending': '/system history print count-only where floating-undo=yes',
    'alive': ':global fmLiveBeat; :put (([/system resource get uptime] - $fmLiveBeat) < 4s)',
}


def query():
    import edge_lab
    return '; '.join([edge_lab.probe(), *EXTRA.values()])


def decode(lines):
    import edge_lab
    data = edge_lab.decode(lines[:-len(EXTRA)])
    for key, value in zip(EXTRA, lines[-len(EXTRA):]):
        if key == 'alive' and value in ('true', 'false'):
            data[key] = int(value == 'true')
        elif key != 'alive' and value.isascii() and value.isdigit():
            data[key] = int(value)
        else:
            raise ValueError("Неполная диагностика")
    return data


def health(pair):
    if set(pair) != {1, 2}:
        raise ValueError("Нужны обе платы")
    issues = []
    for n, st in pair.items():
        want = dict(port=1, mesh5=1, tasks=2, peer=1, alive=1, bridge5=0, invalid=0,
                    pending=0, watch=0, job=0, reserve=0, nat=0, wan_client=0, dns=0,
                    gateway=0, relay=0, dhcp6=0, ra=0, lan3=1, lan4=1, ap=1)
        for k, v in want.items():
            if st[k] != v:
                issues.append(f"{n:02} {k}={st[k]}")
        if st['dhcp'] != st['primary'] or st['dhcp'] > int(n == 1):
            issues.append(f"{n:02} DHCP")
    links, ports, servers = ([n for n in (1, 2) if pair[n][k]] for k in ('wan_link', 'open', 'dhcp'))
    if ports and (ports != links or servers or len(ports) > 1):
        issues.append('Конфликт ETH5')
    if servers and links:
        issues.append('Локальный DHCP при линке')
    mode = ('check' if issues else 'local' if servers else 'external' if ports else
            'dual' if len(links) > 1 else 'isolated')
    return dict(mode=mode, links=links, external=ports, servers=servers, issues=issues)
