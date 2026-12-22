"""План одного статического радиолинка 01–03. Не исполняет команды."""
import re


def static_link(local, peer_mac):
    if type(local) is not int or local not in (1, 3):
        raise ValueError('Этот профиль предназначен только для 01 и 03')
    if (not isinstance(peer_mac, str)
            or not re.fullmatch(r'(?:[0-9A-F]{2}:){5}[0-9A-F]{2}', peer_mac)
            or int(peer_mac[:2], 16) & 1 or peer_mac == '00:00:00:00:00:00'):
        raise ValueError('Нужен индивидуальный MAC физического wlan1')
    remote = 4 - local
    tag = f'FIELD-{local:02d}'
    port = f'fresh-wds{remote:02d}'
    acl = f'{tag}-transport-access-{remote:02d}'
    connect = f'{tag}-transport-connect-{remote:02d}'
    label = f'{tag}-star-{remote:02d}'
    wlan = '/interface wireless'
    mesh = '/interface mesh port'
    add = [
        f'{wlan} access-list add interface=wlan1 mac-address={peer_mac} authentication=yes forwarding=no comment={acl}',
        f'{wlan} connect-list add interface=wlan1 mac-address={peer_mac} connect=yes security-profile=field-transit comment={connect}',
        f'{wlan} wds add name={port} master-interface=wlan1 wds-address={peer_mac} disabled=no',
        f'{mesh} add interface={port} mesh=field-l2 path-cost=100 comment={label} disabled=yes',
        f'{mesh} enable [find where comment={label} and interface={port}]',
    ]
    undo = [
        f'{mesh} remove [find where comment={label} and interface={port}]',
        f'{wlan} wds remove [find where name={port} and wds-address={peer_mac}]',
        f'{wlan} connect-list remove [find where comment={connect} and mac-address={peer_mac}]',
        f'{wlan} access-list remove [find where comment={acl} and mac-address={peer_mac}]',
    ]
    return add, undo
