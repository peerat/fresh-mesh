"""Чтение радиозвезды 01–02, 01–03 без активных кабелей транспорта и ETH5."""
import edge_lab
import edge_live


def checks(n):
    if n not in (1, 2, 3):
        raise ValueError('Нет такого узла')
    common = {
        'identity': (f':put [/system identity get name]', f'FIELD-0{n}'),
        'management': (f'/ip address print count-only where address="10.77.33.1{n}/24" and interface=field-l2 and !disabled', '1'),
        'vap': (':put [/interface wireless get field-ap disabled]', 'false'),
        'hidden': (':put [/interface wireless get wlan1 hide-ssid]', 'true'),
        'wifi': ('/interface wireless print count-only where name=field-ap and ssid="fresh mesh" and security-profile=field-client and wps-mode=disabled', '1'),
        'wds_count': ('/interface wireless registration-table print count-only where wds=yes', '2' if n == 1 else '1'),
        'eth5': ('/interface mesh port print count-only where interface=ether5 and disabled=yes and mesh=field-l2', '1'),
    }
    for peer in {1: (2, 3), 2: (), 3: (1,)}[n]:
        common[f'wds0{peer}'] = (f'/interface wireless wds print count-only where name=fresh-wds0{peer} and running=yes', '1')
        common[f'port0{peer}'] = (f'/interface mesh port print count-only where interface=fresh-wds0{peer} and mesh=field-l2 and !disabled', '1')
    if n == 3:
        common.update({
            'client': ('/ip dhcp-client print count-only where !disabled', '0'),
            'masquerade': ('/ip firewall nat print count-only where !disabled and action=masquerade', '0'),
            'forward': (':put [/ip settings get ip-forward]', 'false'),
            'pending': ('/system history print count-only where floating-undo=yes', '0'),
            'transport': ('/interface mesh port print count-only where disabled=yes and mesh=field-l2 and (interface=ether1 or interface=ether2)', '2'),
        })
    return common


def query(n):
    base = edge_live.query() if n != 3 else edge_lab.probe()
    return '; '.join([base, *(cmd for cmd, _ in checks(n).values())])


def report(samples, *, profile=checks, triangle=False):
    if set(samples) != {1, 2, 3}:
        raise ValueError('Нужны три свежих снимка')
    issues, nodes = [], {}
    for n, lines in sorted(samples.items()):
        spec = profile(n)
        decode = edge_live.decode if n != 3 else edge_lab.decode
        state = nodes[n] = decode(lines[:-len(spec)])
        for (key, (_, want)), value in zip(spec.items(), lines[-len(spec):]):
            if value != want:
                issues.append(f'0{n} {key}')
        expected = dict(wds=2 if triangle or n == 1 else 1, dynamic=(2 if triangle else 1) if n == 2 else 0,
                        transit=0, link2=0, wan_link=0, dhcp=int(n == 1))
        if n == 3:
            expected.update(lan3=1, lan4=1, ap=1, bridge5=0, mesh5=1, dhcp6=0,
                            relay=0, ra=0, dns=0, gateway=0)
        for key, value in expected.items():
            if state[key] != value:
                issues.append(f'0{n} {key}')
    pair = edge_live.health({n: nodes[n] for n in (1, 2)})
    issues.extend(pair['issues'])
    return dict(mode='check' if issues else ('radio-triangle-local' if triangle else 'radio-star-local'),
                servers=[n for n in nodes if nodes[n]['dhcp']], issues=issues)
