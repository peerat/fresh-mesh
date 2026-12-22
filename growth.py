"""Пакетное планирование расширения. Не подключается к платам."""
import json
import re
import sqlite3
from contextlib import closing

import fleet
import planner
import reader
import templates
import topology


class PlanError(ValueError):
    """Безопасное сообщение без данных платы."""


def identify(raw):
    device = fleet.parse(raw.decode())
    models = [model for model in fleet.PROFILES if fleet.matches(
        dict(model=model, role='mesh'), device)]
    if len(models) != 1:
        raise PlanError('Нет однозначного профиля платы. Сначала проверьте модель и драйвер.')
    wlan = [x for x in device['interfaces'] if x['name'] == 'wlan1']
    if len(wlan) != 1 or wlan[0].get('type') != 'wlan':
        raise PlanError('Нужен один физический wlan1 с драйвером wireless.')
    mac = wlan[0].get('mac-address', '').upper()
    if (not re.fullmatch(r'(?:[A-F0-9]{2}:){5}[A-F0-9]{2}', mac)
            or int(mac[:2], 16) & 1 or mac == '00:00:00:00:00:00'):
        raise PlanError('Проверьте MAC wlan1 в снимке.')
    return device, models[0], mac


def _read(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='expansion'").fetchone():
        return []
    return [dict(row) for row in db.execute(
        'SELECT id,model,serial,mac,primary_id AS "primary",backup,snapshot,bundle FROM expansion ORDER BY id')]


def _row(record):
    return dict(id=record['id'], model=record['model'], role='mesh', driver='wireless',
                poe_out=fleet.PROFILES[record['model']][-1], primary=record['primary'],
                backup=record['backup'], staged=True)


def _database(base, write=False):
    path = reader.private_dir(base) / 'boards.sqlite'
    if path.is_symlink():
        raise PlanError('Недопустимая ссылка на реестр.')
    db = sqlite3.connect(path.resolve().as_uri()+('?mode=rwc' if write else '?mode=ro'), uri=True)
    db.row_factory = sqlite3.Row
    return db


def inventory(base, rows):
    if not (base / 'private/boards.sqlite').exists():
        return rows
    with closing(_database(base)) as db:
        extra = _read(db)
        if not extra:
            return rows
        checked = {r['id']: r for r in rows}
        for rec in extra:
            if rec['id'] in checked:
                raise PlanError('Плановый ID уже появился в inventory.json. Сверьте реестр.')
        assigned = {r['id']: r['serial'] for r in db.execute('SELECT id,serial FROM boards')}
        for r in extra:
            if r['id'] in assigned and assigned[r['id']] != r['serial']:
                raise PlanError('Конфликт плановой и зарегистрированной платы.')
        return rows + [dict(_row(r), staged=assigned.get(r['id']) != r['serial']) for r in extra]


def _snapshot(base, n, supplied):
    if n in supplied:
        return supplied[n].read_bytes()
    folder = base / 'private' / f'field{n:02}'
    for name in ('field/fresh-audit.txt', 'initial.txt'):
        if (folder / name).is_file():
            return (folder / name).read_bytes()
    raise PlanError(f'Нужен снимок FIELD-{n:02}. Укажите --known {n} ПУТЬ.')


def _base_steps(row):
    # Общие настройки LAN и выключенных радиоинтерфейсов. Не наследуем
    # старый профиль WAN, DHCP, NAT и разрешения для всех соседей.
    lines = []
    for stage, cmd, _ in templates.build(row):
        if stage in ('lan', 'wifi'):
            lines.append(cmd)
    lines.extend(['/interface wireless set wlan1 wds-mode=static-mesh wds-default-bridge=none disabled=yes',
                  '/ip settings set ip-forward=no',
                  '/ip dns set allow-remote-requests=no'])
    for n in (1, 2, 5):
        tag = 'FM-eth5' if n == 5 else f'FIELD-{row["id"]:02}-transport-ether{n}'
        lines.append(f'/interface mesh port add mesh=field-l2 interface=ether{n} disabled=yes comment={tag}')
    return lines


def _bundle(rows, macs, hashes, added, notes, cable):
    import extension
    drafts = {}
    for n in added:
        row = next(r for r in rows if r['id'] == n)
        drafts.setdefault(n, []).extend(_base_steps(row))
        for target, cmds in extension.render(n, row['primary'], row['backup'], macs, {2}).items():
            drafts.setdefault(target, []).extend(cmds)
    files = {"RETURN.md": (
        "# Возврат расширения\n\n"
        "Сохраните доступ через ETH3 или ETH4 и сверенные копии каждой платы. "
        "Отключите только новые планировщики, затем новые резервные и основные WDS. "
        "По снимку до работ уберите только новые порты и добавленные для них правила соседей. "
        "Если ветвь включает несколько поколений, начните с конечных узлов. "
        "Проверьте FDB исходного клиента, DHCP и доступ по кабелю. "
        "Полное восстановление из backup требует отдельного решения.\n") }
    for n, cmds in drafts.items():
        if any('\n' in c or '\r' in c for c in cmds):
            raise PlanError('Многострочная команда запрещена.')
        files[f'FIELD-{n:02}.rsc'] = (':error "DRAFT - DO NOT IMPORT"\n'
            '# Требуются проверка текущего экспорта, защита управления и страховка.\n'
            + ''.join('# '+c+'\n' for c in cmds))
    manifest = dict(apply=False, added=added, inventory=rows, port=cable, snapshots=hashes,
                    review=notes, files={k: planner.digest(v.encode()) for k, v in files.items()})
    files['manifest.json'] = json.dumps(manifest, sort_keys=True, ensure_ascii=False, indent=2)+'\n'
    return planner.digest(files['manifest.json'].encode()), files


def grow(base, rows, paths, primary=1, backup=None, known=(), port='ether3', stage=False):
    """Выделяет ID в порядке снимков. Одна транзакция на всю очередь."""
    supplied = dict(known)
    if len(supplied) != len(known) or not paths or port not in ('ether3', 'ether4'):
        raise PlanError('Проверьте список узлов и порт.')
    inputs = [p.read_bytes() for p in paths]
    devices = [identify(raw) for raw in inputs]
    if len({d['serial'] for d, _, _ in devices}) != len(paths):
        raise PlanError('Одна плата встречается в пакете дважды.')
    if stage and any(d['serial'].startswith('DEMO') for d, _, _ in devices):
        raise PlanError('Учебную плату нельзя сохранить в плане.')
    if not (base / 'private/boards.sqlite').exists():
        raise PlanError('Для расширения сначала зарегистрируйте ядро 01–02.')
    with closing(_database(base, stage)) as db, db:
        db.execute('BEGIN IMMEDIATE' if stage else 'BEGIN')
        existing = _read(db)
        previous = {r['id']: r for r in existing}
        indexed = {r['id']: r for r in rows if r['role']=='mesh'}
        if set(previous) != {r['id'] for r in rows if 'staged' in r}:
            raise PlanError('Реестр изменился, повторите планирование.')
        if set(supplied) - indexed.keys():
            raise PlanError('Неизвестный узел в --known.')
        boards = {r['id']: r for r in db.execute('SELECT * FROM boards')}
        if set(boards) - indexed.keys():
            raise PlanError('В реестре есть платы вне плана.')
        serials, macs, hashes = {}, {}, {}
        for n, row in indexed.items():
            if n in previous:
                old = previous[n]
                serial, mac, digest = old['serial'], old['mac'], old['snapshot']
                if n in supplied:
                    raw = supplied[n].read_bytes()
                    s, model, radio = identify(raw)
                    if (s['serial'], model, radio) != (serial, row['model'], mac):
                        raise PlanError('Снимок не соответствует ранее добавленному узлу.')
                    digest = planner.digest(raw)
            else:
                raw = _snapshot(base, n, supplied)
                s, model, mac = identify(raw)
                serial, digest = s['serial'], planner.digest(raw)
                if model != row['model'] or n not in boards:
                    raise PlanError(f'Проверьте привязку FIELD-{n:02}.')
            if n in boards and (boards[n]['serial'], boards[n]['model']) != (serial, row['model']):
                raise PlanError('Плата не совпадает с реестром.')
            if serial in serials or mac in macs.values():
                raise PlanError('Дубли плат или MAC в текущем комплекте.')
            serials[serial], macs[n], hashes[n] = n, mac, digest
        if primary not in indexed or (backup is not None and backup not in indexed):
            raise PlanError('Сначала добавьте выбранных соседей.')
        if backup == primary:
            raise PlanError('Основной и резервный соседи должны различаться.')
        free = iter(sorted(set(range(max(4, primary+1, (backup or 0)+1), 90)) - {r['id'] for r in rows}))
        result, records, notes = [], [], {}
        for raw, (dev, model, mac) in zip(inputs, devices):
            serial = dev['serial']
            if serial in serials:
                n = serials[serial]
                if macs[n] != mac or model != indexed[n]['model']:
                    raise PlanError('Смена модели или MAC. Проверьте плату вручную.')
                if n in previous and (previous[n]['primary'], previous[n]['backup']) != (primary, backup):
                    raise PlanError('Смена соседей требует отдельного плана.')
                status = 'existing'
            else:
                if mac in macs.values():
                    raise PlanError('Повтор MAC wlan1.')
                n = next(free, None)
                if n is None:
                    raise PlanError('Закончились адреса управления .11–.99.')
                record = dict(id=n, model=model, serial=serial, mac=mac, primary=primary,
                              backup=backup, snapshot=planner.digest(raw))
                records.append(record)
                indexed[n] = _row(record)
                serials[serial], macs[n], hashes[n] = n, mac, record['snapshot']
                status = 'staged' if stage else 'preview'
            notes[n] = fleet.inspect(indexed[n], dev, port)
            if n in previous and previous[n]['snapshot'] != planner.digest(raw):
                notes[n].append('Снимок изменился. Старый пакет не подтверждает текущую конфигурацию.')
            result.append(dict(id=n, model=model, ip=f'10.77.33.{n+10}', status=status, review=notes[n]))
        layout = topology.plan(list(indexed.values()))
        added = [r['id'] for r in records]
        report = dict(apply=False, nodes=result, parents=layout['parents'], added=added)
        report['existing_bundles'] = sorted({previous[node['id']]['bundle'] for node in result
                                               if node['id'] in previous})
        if records:
            key, files = _bundle(list(indexed.values()), macs, hashes, added, notes, port)
            report.update(fingerprint=key, targets=sorted(f for f in files if f.endswith('.rsc')))
            if stage:
                db.execute('CREATE TABLE IF NOT EXISTS expansion (id INTEGER PRIMARY KEY, model TEXT NOT NULL, '
                           'serial TEXT UNIQUE NOT NULL, mac TEXT UNIQUE NOT NULL, primary_id INTEGER NOT NULL, '
                           'backup INTEGER, snapshot TEXT NOT NULL, bundle TEXT NOT NULL)')
                db.executemany('INSERT INTO expansion VALUES (:id,:model,:serial,:mac,:primary,:backup,:snapshot,:bundle)',
                               [dict(r, bundle=key) for r in records])
                planner.save(base, key, files)
        return report


def preview(rows, groups, failures):
    """Сценарий расширения, без файлов и закрепления адресов."""
    mesh = [r for r in rows if r['role'] == 'mesh']
    used = {r['id'] for r in rows}
    simulated = []
    for count, parent, other in groups:
        if count < 1 or count > 89 - len(used):
            raise PlanError('Недопустимый размер группы или закончились адреса .11–.99.')
        if parent not in used or (other and other not in used):
            raise PlanError('Сначала добавьте выбранных соседей.')
        for _ in range(count):
            n = min(set(range(max(4, parent+1, other+1), 90)) - used, default=None)
            if n is None:
                raise PlanError('Закончились адреса управления.')
            used.add(n)
            simulated.append(n)
            mesh.append(dict(id=n, role='mesh', primary=parent, backup=other or None))
    result = topology.plan(mesh, failures)
    result.update(count=len(mesh), simulated=simulated,
                  staged=[r['id'] for r in mesh if r.get('staged')], free_ids=89-len(used))
    return result


def validate_binding(base, rows, row, snapshot, port):
    """Сверить плановую плату перед явным подтверждением ID."""
    if 'staged' not in row:
        return
    with closing(_database(base)) as db:
        record = next(r for r in _read(db) if r['id'] == row['id'])
        assigned = {r[0] for r in db.execute('SELECT id FROM boards')}
    dev, model, mac = identify(snapshot)
    if (dev['serial'], model, mac) != (record['serial'], record['model'], record['mac']):
        raise PlanError('Подтверждение отклонено. Плата или MAC отличается от плана.')
    if not {p for p in (row['primary'], row['backup']) if p} <= assigned:
        raise PlanError('Сначала подтвердите основные и резервные узлы.')
    if not any(i['name'] == port and 'R' in i['_flags'] for i in dev['interfaces']):
        raise PlanError('Не подтверждён активный кабельный порт.')
    if not any(i.get('interface') == 'field-l2' and i.get('address') == f"10.77.33.{row['id']+10}/24"
               and 'X' not in i['_flags'] for i in dev['addresses']):
        raise PlanError('Для подтверждения нужен снимок настроенной платы с плановым адресом.')
