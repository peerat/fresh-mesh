"""Закрытый лабораторный профиль RSTP. Нет функции записи на MikroTik."""
import json

import fleet
import growth
import planner
import trunk_tree
import port_roles


def roster(base, rows, supplied, additions):
    paths = dict(supplied)
    allowed = {r['id']: r for r in rows if r['role'] == 'mesh'}
    if len(paths) != len(supplied) or set(paths) - allowed.keys():
        raise growth.PlanError('Проверьте ID исходных снимков.')
    if not (base / 'private/boards.sqlite').is_file():
        raise growth.PlanError('Нет реестра плат.')
    devices = {}
    serials, radios = set(), set()

    def register(n, raw, existing):
        s, model, radio = growth.identify(raw)
        if s['serial'].startswith('DEMO') or s['serial'] in serials or radio in radios:
            raise growth.PlanError('Учебный снимок или повтор платы либо радио.')
        if existing and (allowed[n]['model'] != model or not fleet.registry(base, rows, s['serial'], n)):
            raise growth.PlanError(f'Сверьте модель и привязку узла {n:02}.')
        if not existing and fleet.registry(base, rows, s['serial'], n):
            raise growth.PlanError('Плата уже зарегистрирована.')
        version = s['resource']['version'].split()[0]
        packages = [(p['name'], p.get('version')) for p in s['packages']
                    if 'X' not in p['_flags'] and p.get('disabled') != 'yes']
        if (not version.startswith('7.') or any(packages.count((p, version)) != 1 for p in ('wireless','routeros'))
                or any(p.startswith(('wifi-qcom','wifiwave2')) for p, _ in packages)):
            raise growth.PlanError(f'Нужны совместимые routeros и wireless на {n:02}.')
        serials.add(s['serial'])
        radios.add(radio)
        devices[n] = dict(model=model, radio=radio, version=version,
                          snapshot=planner.digest(raw), provisional=not existing)

    for n, row in sorted(allowed.items()):
        if row.get('staged'):
            raise growth.PlanError('Есть неподтверждённая ветвь grow. Сначала сверьте состав.')
        register(n, growth._snapshot(base,n,paths), True)
    free = sorted(set(range(1,90)) - {r['id'] for r in rows})
    if len(additions) > len(free):
        raise growth.PlanError('Закончились адреса управления.')
    for n, path in zip(free, additions):
        register(n, path.read_bytes(), False)
    if not devices:
        raise growth.PlanError('Нет участников.')
    return devices


def render(n, devices, *, adaptive=False, trunks=False):
    """Пустой отдельный стенд. Весь текст неисполняемый, секреты не включены."""
    name = 'br-peer'
    if trunks and (adaptive or set(devices) != set(trunk_tree.NODES)):
        raise ValueError('Для приоритета кабеля нужны узлы 01–03 и фиксированные цены WDS')
    cost = trunk_tree.radio_cost(n) if trunks else 100
    cost_range = '50-150' if adaptive else f'{cost}-{cost}'
    cmds = [
        f'/interface bridge add name={name} protocol-mode=rstp priority=0x8000 '
        'auto-mac=no admin-mac=<UNIQUE_BRIDGE_MAC> ageing-time=10s disabled=yes',
        f'/ip address add address=10.77.33.{n+10}/24 interface={name} disabled=yes',
        '/interface wireless set wlan1 disabled=yes mode=ap-bridge band=2ghz-b/g/n '
        'wireless-protocol=802.11 country="united states" installation=indoor '
        'frequency-mode=regulatory-domain frequency=2462 channel-width=20mhz '
        'ssid="fresh mesh-link" hide-ssid=yes security-profile=field-transit '
        'default-authentication=no default-forwarding=no wps-mode=disabled '
        f'wds-mode=dynamic-mesh wds-default-bridge={name} wds-default-cost={cost} wds-cost-range={cost_range}',
    ]
    for peer, info in sorted(devices.items()):
        if peer == n:
            continue
        addr = info['radio']
        cmds.extend([
            f'/interface wireless access-list add interface=wlan1 mac-address={addr} '
            f'authentication=yes forwarding=no comment=FM-peer-access-{peer:02}',
            f'/interface wireless connect-list add interface=wlan1 mac-address={addr} '
            f'connect=yes security-profile=field-transit comment=FM-peer-connect-{peer:02}'])
    cmds.append('/interface wireless connect-list add interface=wlan1 connect=no comment=FM-peer-deny')
    ports = port_roles.TRUNKS if trunks else (1, 2)
    for number in ports:
        port = f'ether{number}'
        cmds.append(f'/interface bridge port add bridge={name} interface={port} edge=no path-cost=10 disabled=yes')
    clients = ([f'ether{k}' for k in port_roles.CLIENTS] if trunks
               else ['ether3','ether4','field-ap'])
    if fleet.PROFILES[devices[n]['model']][2] == 2:
        clients.append('wlan2')
    for port in clients:
        cmds.append(f'/interface bridge port add bridge={name} interface={port} edge=yes bpdu-guard=yes disabled=yes')
    header = (':error "DRAFT - DO NOT IMPORT"\n'
              '# Только отдельный стенд. Нужны профиль WPA2 field-transit, отдельная клиентская AP,\n'
              '# проверка доступа и снятие старых привязок HWMP+ под страховкой.\n')
    return header + ''.join('# '+cmd+'\n' for cmd in cmds)


def draft(base, rows, known=(), additions=(), *, adaptive=False, trunks=False):
    devices = roster(base,rows,known,additions)
    files = {f'FIELD-{n:02}.rsc': render(n,devices,adaptive=adaptive,trunks=trunks) for n in devices}
    files['RETURN.md'] = ('Изолировать стенд. Остановить новые радиолинки и мост перед возвратом. '
        'По сохранённым экспортам вернуть только изменённые привязки и планировщики. '
        'Проверить управление с кабеля и FDB прежних клиентов. Не подключать два профиля параллельно.\n')
    manifest = dict(profile='peer-rstp-lab', apply=False,
                    nodes={n:{k:v for k,v in d.items() if k!='radio'} for n,d in devices.items()},
                    files={k:planner.digest(v.encode()) for k,v in files.items()})
    if trunks:
        manifest['trunks'] = port_roles.TRUNKS
        manifest['clients'] = port_roles.CLIENTS
        manifest['simulation'] = trunk_tree.check_all()
    if adaptive:
        manifest['wds_cost_range'] = [50,150]
    files['manifest.json'] = json.dumps(manifest,sort_keys=True,indent=2)+'\n'
    key = planner.digest(files['manifest.json'].encode())
    planner.save(base,key,files)
    return dict(apply=False, fingerprint=key, ids=sorted(devices),
                provisional=[n for n,d in devices.items() if d['provisional']],
                versions=sorted({d['version'] for d in devices.values()}))
