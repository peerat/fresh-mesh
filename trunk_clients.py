"""Перенос свободных клиентских портов со старого HWMP+ в RSTP."""
from trunk_stage import BRIDGE, TAG


def remote(n):
    if n not in (2, 3):
        raise ValueError('Только удалённые платы с временным ETH4')
    tag = f'FIELD-{n:02}'
    ports = [(f'ether{k}', f'{tag}-lan-ether{k}') for k in (2, 3)]
    if n == 2:
        ports.append(('wlan2', 'FIELD-02-wifi-wlan2'))
    commands = []
    for name, comment in ports:
        commands.extend([
            f'/interface mesh port remove [find where interface={name} and mesh=field-l2 and comment={comment}]',
            f'/interface bridge port add bridge={BRIDGE} interface={name} comment={comment} edge=auto',
        ])
    commands += [
        f'/interface list member set [find where list=LAN and interface=field-l2 and comment={tag}-LAN] interface={BRIDGE}',
        f'/ip firewall filter set [find where in-interface=field-l2 and !disabled and comment~"^(FIELD-{n:02}-|FM-control|FM-observe-v1)"] in-interface={BRIDGE}',
        f'/ip address set [find where interface=field-l2 and comment={tag}-lan-node and address=10.77.33.{10+n}/24] interface={BRIDGE}',
    ]
    return commands


def finish(n):
    """After physical removal of temporary cables, from the new bridge only."""
    if type(n) is not int or n not in (1, 2, 3):
        raise ValueError('Unknown node')
    commands = [
        '/ip service set ssh available-from=10.77.33.2/32',
        f'/ip address remove [find where comment=FM-trunk-maint and address=10.77.35.{10+n}/24]',
        '/ip firewall filter remove [find where chain=input and comment=FM-trunk-maint]',
        f'/ip address remove [find where comment=FM-trunk-probe and address=198.18.0.{n}/29]',
        '/ip firewall filter remove [find where chain=input and comment=FM-trunk-probe]',
        f'/interface mesh disable [find where name=field-l2 and comment=FIELD-{n:02}-lan-l2]',
    ]
    for port in ((2, 3, 4) if n == 1 else (4,)):
        comment = f'FIELD-{n:02}-lan-ether{port}'
        commands.extend([
            f'/interface mesh port remove [find where interface=ether{port} and mesh=field-l2 and comment={comment}]',
            f'/interface bridge port add bridge={BRIDGE} interface=ether{port} comment={comment} edge=auto',
        ])
    return commands
