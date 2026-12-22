"""Isolated RouterOS trunk trial. Each phase requires confirmation on all boards."""
from port_roles import TRUNKS
from trunk_tree import NODES, WIRE_COST, radio_cost

BRIDGE = 'br-fm-trunks'
TAG = 'FM-trunks-v1'
LEGACY = {1: 'fresh-pair-01-02', 3: 'fresh-radio03'}


def phases(n):
    """Preserve the management network and keep all client ports out of the trial."""
    if type(n) is not int or n not in NODES:
        raise ValueError('Нужен один из узлов 01–03')
    prepare = [
        f'/interface bridge add name={BRIDGE} comment={TAG} protocol-mode=rstp '
        f'priority=0x8000 auto-mac=no admin-mac=02:77:35:00:00:{n:02} disabled=yes',
    ]
    detach = []
    if n in LEGACY:
        detach.append(f'/system scheduler disable [find where name={LEGACY[n]}]')
    detach.append('/interface wireless disable wlan1')
    # Stop all old WDS links before any radio can enter the new bridge.
    for peer in NODES:
        if peer == n or n == 2:
            continue
        wds = f'fresh-wds{peer:02}'
        detach.extend([
            f'/interface mesh port remove [find where mesh=field-l2 and interface={wds}]',
            f'/interface wireless wds remove [find where name={wds} and master-interface=wlan1]',
        ])
    ports = []
    for port in TRUNKS:
        name = f'ether{port}'
        detach.append(f'/interface mesh port remove [find where mesh=field-l2 and '
                      f'interface={name} and comment=FIELD-{n:02}-transport-{name}]')
        ports.append(f'/interface bridge port add interface={name} bridge={BRIDGE} '
                     f'edge=no point-to-point=auto path-cost={WIRE_COST} comment={TAG}')
    cost = radio_cost(n)
    ports.extend([
        f'/interface wireless set wlan1 wds-mode=dynamic-mesh wds-default-bridge={BRIDGE} '
        f'wds-default-cost={cost} wds-cost-range={cost}-{cost}',
        f'/interface bridge enable [find where name={BRIDGE} and comment={TAG}]',
    ])
    return dict(prepare=prepare, detach=detach, ports=ports,
                radio=['/interface wireless enable wlan1'])


def readiness(n):
    """Read-only checks. Run again immediately before opening the Safe Mode window."""
    phases(n)
    checks = {
        'unused_name': (f'/interface bridge print count-only where name={BRIDGE}', 0),
        'quiet_history': ('/system history print count-only where floating-undo=yes', 0),
        'stations': ('/interface wireless print count-only where name=wlan1 and '
                     'mode=ap-bridge and security-profile=field-transit and !disabled', 1),
        'dhcp': ('/ip dhcp-server print count-only where !disabled', 0),
        'fixed_wds': ('/interface wireless wds print count-only where !dynamic', 0 if n == 2 else 2),
    }
    for port in TRUNKS:
        checks[f'empty{port}'] = (
            f'/interface ethernet print count-only where name=ether{port} and running=yes', 0)
        checks[f'owner{port}'] = (
            f'/interface mesh port print count-only where mesh=field-l2 and interface=ether{port} '
            f'and comment=FIELD-{n:02}-transport-ether{port}', 1)
    if n in LEGACY:
        checks['controller'] = (
            f'/system scheduler print count-only where name={LEGACY[n]} and !disabled', 1)
    return checks


def radio_snapshot():
    """Inspect both ends before connecting Ethernet. The WDS names are dynamic."""
    return (
        f'/interface bridge monitor {BRIDGE} once; '
        f':foreach p in=[/interface bridge port find where bridge={BRIDGE} and dynamic] do={{'
        ':put "===WDS==="; /interface bridge port monitor $p once}'
    )


def check_radio(n, raw, *, root=1, preferred=None):
    """Full radio triangle, with either the original or uplink-root profile."""
    if type(root) is not int or root not in NODES:
        raise ValueError('Неизвестный профиль корня')
    if preferred is None:
        preferred = root != 1
    if type(preferred) is not bool or (not preferred and root != 1):
        raise ValueError('Неверный приоритет полного треугольника')
    priority = '0x7000' if preferred else '0x8000'
    root_id = f'{priority}.02:77:35:00:00:{root:02}'
    from peer_bpdu import fields_from, inspect_port
    header, *ports = raw.split('===WDS===')
    bridge = fields_from(header)
    if (n not in NODES or len(ports) != 2 or bridge.get('state') != 'enabled'
            or bridge.get('root-bridge-id') != root_id
            or bridge.get('root-path-cost') != str(0 if n == root else radio_cost(n))):
        raise ValueError('Неполное дерево или неверный корень')
    roles = []
    for port in ports:
        blocked = fields_from(port).get('role') == 'alternate-port'
        roles.append(inspect_port(port, blocked=blocked, cost=radio_cost(n)))
    low, high = sorted(set(NODES) - {root}, key=radio_cost)
    expected = {root: ['designated-port', 'designated-port'],
                low: ['designated-port', 'root-port'],
                high: ['alternate-port', 'root-port']}
    if sorted(roles) != expected[n]:
        raise ValueError('Не совпали роли WDS')
    return sorted(roles)
