"""fresh mesh. Локальные черновики и чтение, без записи в RouterOS."""
import argparse
import json
import os
import pathlib
import re
import sqlite3
import subprocess  # сохранён для совместимости с тестами SSH

import fleet
import growth
import mesh_status
import peer
import peer_profile
import planner
import reader
import simulation
import transparent
import edge_lab
import star_check
import triangle
import radio_reserve
import edge_router
import edge_live

BASE = pathlib.Path(__file__).resolve().parent
REG = BASE / "inventory.json"
KNOWN = {name: p[-1] for name, p in fleet.PROFILES.items()}

def check(rows):
    used = set()
    for r in rows:
        n = r["id"]
        if type(n) is not int or not 1 <= n <= 89 or n in used:
            raise ValueError(f"Недоступный ID {n}")
        used.add(n)
        if r["role"] == "candidate":
            validate_model(r["model"])
            if r.get("driver") is not None or r.get("poe_out") is not None:
                raise ValueError("Кандидат без профиля")
            continue
        if (r["role"] != "mesh" or r["model"] not in KNOWN or
            r["driver"] != "wireless" or r["poe_out"] != KNOWN[r["model"]]):
            raise ValueError(f"Непроверенный профиль {n}")
    return used

def validate_model(model):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9 ._+/()-]{0,80}", model):
        raise ValueError("Проверь модель")

def propose(rows, model):
    validate_model(model)
    free = sorted(set(range(1, 90)) - check(rows))
    if not free:
        raise ValueError("Исчерпан план адресации")
    return dict(id=free[0], model=model, role="candidate", driver=None, poe_out=None)

def audit(host, user):
    return reader.audit(host, user, BASE)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    subs.add_parser("wds-watch", help="Разбор журнала WDS, FDB и трёх путей").add_argument("log", type=pathlib.Path)
    subs.add_parser("wds-sim", help="Отказы и восстановление WDS на модели 03").add_argument(
        "scenario", choices=("stuck", "outage", "flap", "both_down"))
    trial = subs.add_parser("radio-round", help="Офлайн-модель согласования и возврата канала")
    trial.add_argument("count", type=int, choices=range(2, 90), metavar="2..89")
    trial.add_argument("--fault", choices=("none", "partition", "late", "loss", "reboot"), default="none")
    subs.add_parser("path-review", help="Сравнение Ethernet и WDS при едином сроке ответа").add_argument("folder", type=pathlib.Path)
    subs.add_parser("tx-compare", help="Сравнение штатной мощности, шага и возврата").add_argument("folder", type=pathlib.Path)
    subs.add_parser("tx-review", help="Потери и задержки до, во время и после пробы TX").add_argument("folder", type=pathlib.Path)
    subs.add_parser("radio-review", help="Сравнение каналов и обратная связь по RX, офлайн").add_argument("folder", type=pathlib.Path)
    subs.add_parser("plan", help="Целевые ID и адреса")
    subs.add_parser("mesh-query", help="Общая команда чтения радиодерева")
    subs.add_parser("mesh-status", help="Сверка связей зарегистрированных плат").add_argument(
        "files", nargs="+", type=pathlib.Path)
    subs.add_parser("time-status", help="Сверить источники времени и запуск наблюдения")
    subs.add_parser("edge-handoff-sim", help="Передача роли с отказами в локальной модели")
    subs.add_parser("edge-lease-audit", help="Сверить занятость локального пула на 01–03 без записи")
    subs.add_parser("edge-ack-health", help="Сверить подтверждения DHCP и ETH5 на трёх платах")
    subs.add_parser("edge-wire-health", help="Сверить два раунда автономного наблюдения ETH5")
    subs.add_parser("edge-shadow", help="Сравнить решения DHCP и ETH5 трёх плат без переключения")
    edge_sim = subs.add_parser("edge-sim", help="Моделировать согласование DHCP и ETH5")
    edge_sim.add_argument("scenario", type=pathlib.Path)
    cost = subs.add_parser("script-cost", help="Время разбора заданий без их запуска")
    cost.add_argument("--rounds", type=int, choices=range(3,10), default=5)
    load = subs.add_parser("fleet-load", help="Нагрузка CPU и состояние DHCP на 01–03 без записи")
    load.add_argument("--count",type=int,default=60)
    subs.add_parser("peer-health", help="Проверить фоновый расчёт WDS на 01–03")
    subs.add_parser("peer-exchange", help="Короткая автономная проверка ICMP между платами")
    subs.add_parser("peer-local", help="Сверить расчёт путей на самих MikroTik без записи")
    discover = subs.add_parser("peer-discover", help="Опрос доверенных плат по SSH и прогноз путей")
    discover.add_argument("--updates", type=int, choices=range(1,61), default=1, metavar="1..60")
    discover.add_argument("--down", type=int, nargs="+", default=[], help="Смоделировать уход узлов")
    discover.add_argument("--rounds", type=int, choices=range(3,16), default=3, metavar="3..15")
    sim = subs.add_parser("peer-sim", help="Перестроение при произвольной видимости")
    sim.add_argument("scenario", type=pathlib.Path)
    sim.add_argument("--optimize", action="store_true", help="Подобрать центр по худшему направлению")
    observe = subs.add_parser("peer-observe", help="Модель по подтверждённым регистрациям mesh-query")
    observe.add_argument("files", nargs="+", type=pathlib.Path)
    observe.add_argument("--down", action="append", type=int, default=[])
    observe.add_argument("--loss", nargs=2, type=int, action="append", default=[])
    pd = subs.add_parser("peer-draft", help="Заблокированные черновики RSTP для всего комплекта")
    pd.add_argument("--trunks", action="store_true", help="Тройка 01–03, RSTP на ETH1/5 и WDS")
    subs.add_parser("trunk-check", help="Перебор кабельных и радиосвязей 01–03")
    pd.add_argument("--adaptive", action="store_true", help="Динамическая стоимость WDS 50–150 на стенде")
    pd.add_argument("--known", action="append", nargs=2, default=[], metavar=("ID","SNAPSHOT"))
    pd.add_argument("--new", action="append", type=pathlib.Path, default=[], metavar="SNAPSHOT")
    tree = subs.add_parser("tree", help="План дерева и проверка отказов без оборудования")
    tree.add_argument("--branch", nargs=3, type=int, action="append", default=[],
                      metavar=("COUNT", "PRIMARY", "BACKUP"), help="Добавить группу в модель, 0 без резерва")
    tree.add_argument("--down", action="append", type=int, default=[])
    tree.add_argument("--loss", nargs=2, type=int, action="append", default=[])
    grow = subs.add_parser("grow", help="Добавить пакет плат в локальный план без записи на MikroTik")
    grow.add_argument("snapshots", type=pathlib.Path, nargs="+")
    grow.add_argument("--primary", type=int, default=1)
    grow.add_argument("--backup", type=int)
    grow.add_argument("--port", choices=("ether3", "ether4"), default="ether3")
    grow.add_argument("--known", action="append", nargs=2, default=[], metavar=("ID","SNAPSHOT"))
    grow.add_argument("--stage", action="store_true", help="Сохранить плановые ID и черновики в private/")
    bridge = subs.add_parser("transparent", help="План прозрачной пары без записи")
    bridge.add_argument("--uplink", required=True, type=int, choices=[1, 2])
    bridge.add_argument("--network", help="Подсеть заказчика в формате CIDR")
    for prefix, desc in (("star", "Радиозвезда"), ("triangle", "Лабораторный треугольник"),
                         ("reserve", "Звезда с резервом 03")):
        one = subs.add_parser(prefix + "-query", help=desc + ", чтение узла")
        one.add_argument("node", type=int, choices=(1, 2, 3))
        subs.add_parser(prefix + "-status", help=desc + ", ответы 01 02 03 без аплинков").add_argument(
            "files", nargs=3, type=pathlib.Path)
    subs.add_parser("live-query", help="Команда чтения постоянного профиля ETH5")
    live = subs.add_parser("live-status", help="Состояние пары по двум ответам live-query")
    live.add_argument("first", type=pathlib.Path)
    live.add_argument("second", type=pathlib.Path)
    subs.add_parser("edge-return-query", help="Чтение состояния ETH5 и правил после возврата")
    post = subs.add_parser("edge-return", help="Проверить два ответа edge-return-query")
    post.add_argument("first", type=pathlib.Path)
    post.add_argument("second", type=pathlib.Path)
    subs.add_parser("edge-query", help="Команда чтения состояния ETH5 для каждой платы")
    edge = subs.add_parser("edge-status", help="Проверить два ответа edge-query без применения")
    edge.add_argument("first", type=pathlib.Path)
    edge.add_argument("second", type=pathlib.Path)
    subs.add_parser("simulate", help="Модель DHCP и шлюза")
    subs.add_parser("candidate", help="Предложить свободный ID").add_argument("model")
    read = subs.add_parser("audit", help="Прочитать одну плату по SSH")
    read.add_argument("ip")
    read.add_argument("user")
    for name in ("inspect", "reserve", "draft", "verify"):
        cmd = subs.add_parser(name, help={
            "inspect": "Проверить снимок узла",
            "reserve": "Закрепить ID в локальном реестре",
            "draft": "Сохранить заблокированные план и возврат",
            "verify": "Повторно сверить пакет по SHA-256",
        }[name])
        cmd.add_argument("id", type=int)
        cmd.add_argument("snapshot", type=pathlib.Path)
        cmd.add_argument("--port", required=True, choices=("ether3", "ether4"))
        if name in ("draft", "verify"):
            cmd.add_argument("--export", type=pathlib.Path)
        if name == "verify":
            cmd.add_argument("fingerprint")
    group = subs.add_parser("fleet", help="Проверить снимки комплекта")
    group.add_argument("--node", nargs=3, action="append", required=True,
                       metavar=("ID", "SNAPSHOT", "PORT"))
    sums = subs.add_parser("checksums", help="Размер и SHA-256 двух файлов")
    sums.add_argument("backup", type=pathlib.Path)
    sums.add_argument("export", type=pathlib.Path)
    a = parser.parse_args()
    rows = json.loads(REG.read_text(encoding="utf-8"))
    check(rows)
    rows = growth.inventory(BASE, rows)
    check(rows)
    if a.action == "wds-watch":
        from wds_watch import review
        with a.log.open(encoding="utf-8") as stream:
            result = review(json.loads(line) for line in stream)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif a.action == "wds-sim":
        from wds_recovery import simulate
        for step in simulate(a.scenario):
            leg, verified, op = step['status']
            print(f"{step['tick']:02}  {('закрыто','03–01','03–02','оба')[leg]:8} "
                  f"{'подтверждено' if verified else 'без подтверждения':18} {op}")
    elif a.action == "radio-round":
        from radio_round import simulate
        print(json.dumps(simulate(a.count, a.fault), ensure_ascii=False, indent=2))
    elif a.action == "path-review":
        from path_review import review
        print(json.dumps(review(a.folder), ensure_ascii=False, indent=2))
    elif a.action == "tx-compare":
        from tx_compare import review
        print(json.dumps(review(a.folder), ensure_ascii=False, indent=2))
    elif a.action == "tx-review":
        from tx_windows import review
        print(json.dumps(review(a.folder), ensure_ascii=False, indent=2))
    elif a.action == "radio-review":
        from channel_trial import review
        print(json.dumps(review(a.folder), ensure_ascii=False, indent=2))
    elif a.action == "mesh-query":
        print(mesh_status.query())
    elif a.action == "mesh-status":
        result = mesh_status.report(BASE, rows, [p.read_text(encoding="utf-8").splitlines() for p in a.files])
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if result["issues"]:
            raise SystemExit(2)
    elif a.action == "time-status":
        import time_check
        result = time_check.status(BASE,rows)
        print(json.dumps(result,ensure_ascii=False,indent=2))
        if not result['healthy']:
            raise SystemExit(2)
    elif a.action == "edge-handoff-sim":
        import edge_handoff
        print(json.dumps(edge_handoff.exercise(), indent=2))
    elif a.action == "edge-lease-audit":
        import edge_lease_audit
        result = edge_lease_audit.run(BASE, rows)
        print(json.dumps(result, indent=2))
        if not result['stable']:
            raise SystemExit(2)
    elif a.action == "edge-sim":
        import peer_edge
        print(json.dumps(peer_edge.simulate(json.loads(a.scenario.read_text(encoding="utf-8"))), indent=2))
    elif a.action == "edge-ack-health":
        import edge_ack_health
        result = edge_ack_health.run(BASE, rows)
        print(json.dumps(result, indent=2))
        if not result['consistent']:
            raise SystemExit(2)
    elif a.action == "edge-wire-health":
        import edge_wire_health
        result = edge_wire_health.run(BASE,rows)
        print(json.dumps(result,indent=2))
        if not result['consistent']:
            raise SystemExit(2)
    elif a.action == "edge-shadow":
        import edge_shadow
        result = edge_shadow.run(BASE, rows)
        print(json.dumps(result, indent=2))
        if not result['consistent'] or result['phase'] != 'matching':
            raise SystemExit(2)
    elif a.action == "script-cost":
        import script_cost
        result = script_cost.run(BASE,rows,a.rounds)
        print(json.dumps(result, indent=2))
        if not result["complete"]:
            raise SystemExit(2)
    elif a.action == "fleet-load":
        import fleet_load
        result = fleet_load.run(BASE,rows,a.count)
        print(json.dumps(result, indent=2))
        if not result['complete']:
            raise SystemExit(2)
    elif a.action == "peer-health":
        import peer_health
        result = peer_health.run(BASE,rows)
        print(json.dumps(result,ensure_ascii=False,indent=2))
        if not result['consistent']:
            raise SystemExit(2)
    elif a.action == "peer-exchange":
        import peer_exchange
        result = peer_exchange.run(BASE,rows)
        print(json.dumps(result,ensure_ascii=False,indent=2))
        if not result['complete']:
            raise SystemExit(2)
    elif a.action == "peer-local":
        import peer_local
        print(json.dumps(peer_local.run(BASE, rows), ensure_ascii=False, indent=2))
    elif a.action == "peer-discover":
        import peer_discovery
        warning = False
        for result in peer_discovery.watch(BASE, rows, a.rounds, a.updates):
            if a.down:
                result['simulation'] = peer_discovery.without(result['model'], a.down)
            print(json.dumps(result, ensure_ascii=False, indent=2 if a.updates==1 else None), flush=True)
            warning |= (len(result['model']) != 1 or
                        any(result[k] for k in ('missing','unknown','ambiguous_ports','excluded')))
        if warning:
            raise SystemExit(2)
    elif a.action == "peer-sim":
        import peer_discovery
        simulate_peer = peer_discovery.optimize if a.optimize else peer.simulate
        result = simulate_peer(json.loads(a.scenario.read_text(encoding="utf-8")))
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif a.action == "peer-observe":
        result = peer.observed(BASE, rows, [p.read_text(encoding="utf-8").splitlines()
                                          for p in a.files], a.down, a.loss)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if result["missing"] or result["one_way"] or result["unknown"]:
            raise SystemExit(2)
    elif a.action == "trunk-check":
        import trunk_tree
        print(json.dumps(trunk_tree.check_all(), indent=2))
    elif a.action == "peer-draft":
        result = peer_profile.draft(BASE, rows, [(int(n), pathlib.Path(p)) for n,p in a.known], a.new, adaptive=a.adaptive, trunks=a.trunks)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif a.action == "tree":
        try:
            result = growth.preview(rows, a.branch, a.down + a.loss)
        except ValueError as exc:
            parser.error(str(exc))
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif a.action == "grow":
        try:
            result = growth.grow(BASE, rows, a.snapshots, a.primary, a.backup,
                                 [(int(n), pathlib.Path(path)) for n, path in a.known], a.port, a.stage)
        except ValueError as exc:
            # Не выводим неочищенные поля недоверенного снимка.
            if isinstance(exc, growth.PlanError):
                parser.error(str(exc))
            parser.error("Проверьте структуру снимков, модели, номера и радиоинтерфейсы.")
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif a.action == "audit":
        print(audit(a.ip, a.user))
    elif a.action == "candidate":
        print(json.dumps(propose(rows, a.model), ensure_ascii=False, indent=2))
    elif a.action == "transparent":
        try:
            result = transparent.plan(rows, a.uplink, a.network)
        except ValueError as exc:
            parser.error(str(exc))
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif a.action in ("star-query", "triangle-query", "reserve-query"):
        profile = {"star-query": star_check, "triangle-query": triangle, "reserve-query": radio_reserve}[a.action]
        print(profile.query(a.node))
    elif a.action in ("star-status", "triangle-status", "reserve-status"):
        profile = {"star-status": star_check, "triangle-status": triangle, "reserve-status": radio_reserve}[a.action]
        report = profile.report({i: p.read_text(encoding="utf-8").splitlines()
                                    for i, p in enumerate(a.files, 1)})
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if report["issues"]:
            raise SystemExit(2)
    elif a.action == "live-query":
        print(edge_live.query())
    elif a.action == "live-status":
        pair = {n: edge_live.decode(p.read_text(encoding="utf-8").splitlines())
                for n,p in enumerate((a.first, a.second), 1)}
        report = edge_live.health(pair)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if report["issues"]:
            raise SystemExit(2)
    elif a.action == "edge-return-query":
        print(edge_router.return_query())
    elif a.action == "edge-return":
        issues = {f"FIELD-{n:02}": edge_router.return_issues(path.read_text(encoding="utf-8").splitlines())
                  for n, path in enumerate((a.first, a.second), 1)}
        print(json.dumps(issues, indent=2))
        if any(issues.values()):
            raise SystemExit(2)
    elif a.action == "edge-query":
        print(edge_lab.probe())
    elif a.action == "edge-status":
        try:
            replies = {n: path.read_text(encoding="utf-8").splitlines()
                       for n, path in enumerate((a.first, a.second), 1)}
            print(json.dumps(edge_lab.report(replies), ensure_ascii=False, indent=2))
        except (ValueError, OSError) as exc:
            parser.error(str(exc))
    elif a.action == "simulate":
        print(json.dumps(simulation.run(), ensure_ascii=False, indent=2))
    elif a.action == "plan":
        for r in rows:
            n = r["id"]
            status = "в плане" if r.get("staged") else r["role"]
            print(f'FIELD-{n:02}  10.77.33.{10+n}  {r["model"]}  {status}  PoE OUT off')
    elif a.action == "fleet":
        devices = {}
        for number, path, cable in a.node:
            n = int(number)
            if n in devices:
                raise SystemExit("Повтор ID")
            devices[n] = fleet.parse(pathlib.Path(path).read_text(encoding="utf-8")), cable
        errors = fleet.crosscheck(rows, devices)
        for n, (s, _) in devices.items():
            bound = fleet.registry(BASE, rows, s["serial"], n)
            print(f"FIELD-{n:02} | резерв ID: {('да' if bound else 'нет')}")
        print("Применение заблокировано")
        if errors:
            print("\n".join(errors))
            raise SystemExit(2)
    elif a.action == "checksums":
        if a.backup.samefile(a.export):
            raise ValueError
        for label, path in (("backup", a.backup), ("export", a.export)):
            data = path.read_bytes()
            if not data:
                raise ValueError
            print(label, len(data), planner.digest(data))
    else:
        row = next((r for r in rows if r["id"] == a.id), None)
        if not row:
            raise ValueError
        if a.action in ("draft", "verify") and "staged" in row:
            parser.error("Для расширенного комплекта используйте grow. Старый draft предполагает все связи.")
        raw = a.snapshot.read_bytes()
        s = fleet.parse(raw.decode())
        issues = fleet.inspect(row, s, a.port)
        if a.action == "reserve":
            growth.validate_binding(BASE, rows, row, raw, a.port)
        if a.action == "reserve" and (not fleet.matches(row, s) or s["serial"].startswith("DEMO")):
            raise SystemExit("Для резерва нужна своя плата с подтверждённым профилем")
        try:
            bound = fleet.registry(BASE, rows, s["serial"], a.id, a.action == "reserve")
        except ValueError:
            raise SystemExit("Конфликт реестра или замена платы. Сверь ID и наклейку.") from None
        print(f"FIELD-{a.id:02} | резерв ID: {('да' if bound else 'нет')} | применение заблокировано")
        for issue in issues:
            print("!", issue)
        if a.action in ("draft", "verify"):
            export = a.export.read_bytes() if a.export else None
            if export is not None and not export.strip():
                raise ValueError
            key, files = planner.bundle([r for r in rows if "staged" not in r], row, raw, export, a.port, issues, bound)
            if a.action == "verify":
                if a.fingerprint != key or not (reader.private_dir(BASE) / key).is_dir():
                    raise SystemExit("План устарел или отсутствует. Пересчитай draft.")
            print(planner.save(BASE, key, files))
            print(json.loads(files["manifest.json"])["changes"])
        if a.action == "inspect" and issues:
            raise SystemExit(2)


if __name__ == "__main__":
    try:
        main()
    except growth.PlanError as exc:
        raise SystemExit(str(exc)) from None
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, sqlite3.Error):
        raise SystemExit("Проверь входные файлы, поля снимка, профиль и локальные права.") from None
