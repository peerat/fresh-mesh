"""Проверка радиодерева по ответам произвольного числа зарегистрированных плат."""
import re

import fleet
import topology


def query():
    return '; '.join([
        ':put [/system identity get name]', ':put [/system routerboard get serial-number]',
        ':put [/interface wireless get wlan1 mac-address]',
        '/interface mesh port print count-only where active-port-type=WDS and mesh=field-l2',
        '/interface mesh port print count-only where mesh=field-l2 and !disabled and (interface=ether1 or interface=ether2)',
        '/interface ethernet print count-only where running=yes and (name=ether1 or name=ether2)',
        '/interface mesh port print count-only where mesh=field-l2 and interface=ether5 and !disabled',
        '/interface ethernet print count-only where running=yes and name=ether5',
        '/ip dhcp-server print count-only where !disabled',
        '/interface mesh port print count-only where mesh=field-l2 and !disabled and (interface=ether3 or interface=ether4 or interface=field-ap)',
        '/interface wireless print count-only where name=field-ap and ssid="fresh mesh" and !disabled',
        '/system history print count-only where floating-undo=yes',
        ':foreach fmReg in=[/interface wireless registration-table find where wds=yes] do={ '
        ':put [/interface wireless registration-table get $fmReg mac-address] }',
        ':put "end"'])


def _mac(value):
    if (not re.fullmatch(r'(?:[A-F0-9]{2}:){5}[A-F0-9]{2}', value)
            or value == '00:00:00:00:00:00' or int(value[:2], 16) & 1):
        raise ValueError('Некорректный MAC')
    return value


def decode(lines):
    v = [s.strip() for s in lines if s.strip()]
    if (len(v) < 13 or v[-1] != 'end' or not re.fullmatch('FIELD-[0-9]{2}', v[0])
            or not re.fullmatch('[A-Z0-9]{4,32}', v[1])
            or any(not re.fullmatch('[0-9]{1,3}', x) for x in v[3:12])):
        raise ValueError('Неполный ответ платы')
    return (int(v[0][-2:]), v[1], _mac(v[2]), tuple(map(int, v[3:12])),
            [_mac(x) for x in v[12:-1]])


def report(base, rows, replies):
    active = [r for r in rows if r['role'] == 'mesh' and not r.get('staged')]
    normal = topology.plan(active)['parents']
    samples, owners = {}, {}
    for lines in replies:
        n, serial, radio, stats, peers = decode(lines)
        if (n not in normal or n in samples or radio in owners
                or not fleet.registry(base, rows, serial, n)):
            raise ValueError('Повтор или чужая плата')
        owners[radio] = n
        samples[n] = stats, peers
    issues, paths, servers, links, opened = [], {}, [], [], []
    for n in sorted(normal.keys() - samples.keys()):
        issues.append(f'{n:02} нет ответа')
    for n in sorted(samples):
        stats, peers = samples[n]
        wds, ports, wired, wan, link, dhcp, lan, ap, pending = stats
        if len(peers) != wds or len(set(peers)) != wds or any(p not in owners for p in peers):
            issues.append(f'{n:02} проверьте регистрацию и порты WDS')
        paths[n] = {owners[p] for p in peers if p in owners}
        if n in paths[n] or ports != (2 if n == 2 else 0) or wired:
            issues.append(f'{n:02} нарушена радиосхема или подключён кабель транспорта')
        if lan != 3 or ap != 1 or pending:
            issues.append(f'{n:02} проверьте LAN, точку доступа и Safe Mode')
        if dhcp:
            servers.append(n)
        if link:
            links.append(n)
        if wan:
            opened.append(n)
        if max(dhcp, link, wan) > 1 or (n > 2 and (link or wan)):
            issues.append(f'{n:02} проверьте DHCP и ETH5')
    actual = {}
    for row in active:
        n = row['id']
        if n not in paths:
            continue
        if any(n not in paths[p] for p in paths[n]):
            issues.append(f'{n:02} односторонняя регистрация')
        upstream = sorted(p for p in paths[n] if p < n)
        backup = row.get('backup', 2 if n == 3 else None)
        if n == 1:
            actual[n] = None
        elif len(upstream) != 1 or upstream[0] not in (normal[n], backup):
            issues.append(f'{n:02} нет единственного разрешённого пути')
        else:
            actual[n] = upstream[0]
    if not links:
        if servers != [1] or opened:
            issues.append('Нарушен локальный режим')
    elif servers or (len(links) == 1 and opened != links) or (len(links) > 1 and opened):
        issues.append('Проверьте переключение внешнего DHCP')
    return dict(mode='check' if issues else 'radio-tree', parents=actual,
                reserve=sorted(n for n in actual if actual[n] != normal[n]),
                staged=[r['id'] for r in rows if r.get('staged')],
                dhcp=servers, uplinks=opened, issues=issues)
