"""Сравнение ограниченного подмножества RouterOS export без интерпретации скриптов."""
import hashlib
import json
import re
import shlex
import tempfile
from collections import Counter
from pathlib import Path

import templates
from reader import private_dir


def digest(data):
    return hashlib.sha256(data).hexdigest()


def normalize(text):
    menu = []
    records = []
    for line in re.sub(r"\\\r?\n[ \t]*", "", text).splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        tokens = shlex.split(line, comments=False)
        if tokens[0].startswith("/"):
            index = next((i for i, t in enumerate(tokens) if t in ("add", "set")), len(tokens))
            menu = tokens[:index]
            tokens = tokens[index:]
        if not tokens:
            continue
        if not menu or tokens[0] not in ("add", "set"):
            raise ValueError("Неоднозначная команда экспорта")
        params = {}
        selector = []
        for t in tokens[1:]:
            k, sep, v = t.partition("=")
            if not sep or (selector and selector[-1] != "]" and selector[0] == "["):
                selector.append(t)
            elif k in params:
                raise ValueError("Повтор поля экспорта")
            else:
                params[k] = v
        records.append((" ".join(menu), tokens[0], tuple(selector), params))
    return records


def compare(steps, export):
    observed = normalize(export)
    states = []
    desired = [normalize(cmd)[0] for _, cmd, _ in steps]
    for path, verb, selector, want in desired:
        if verb == "add":
            matched = [p for m, v, _, p in observed if m == path and v == verb
                       and p.get("comment") == want["comment"]]
            keys = {
                "/ip address": "address", "/interface mesh port": "interface",
                "/ip dhcp-client": "interface", "/ip dhcp-server": "interface",
                "/ip dhcp-server network": "address",
            }
            key = keys.get(path, "name")
            collision = any(m == path and v == verb and key in want and p.get(key) == want[key]
                            and p.get("comment") != want["comment"] for m, v, _, p in observed)
            if collision or len(matched) > 1:
                state = "conflict"
            elif not matched:
                state = "missing"
            elif matched[0] != want:
                state = "drift"
            else:
                state = "same"
        else:
            matched = [p for m, v, sel, p in observed if (m, v, sel) == (path, verb, selector)]
            final = {k: value for m, v, sel, p in desired if (m, v, sel) == (path, verb, selector)
                     for k, value in p.items()}
            current = {k: value for p in matched for k, value in p.items()}
            state = "same" if final.items() <= current.items() else "review"
        states.append(state)
    # Порядок в каждой цепочке существенен даже при совпадении атрибутов.
    for path in ("/ip firewall filter", "/ipv6 firewall filter", "/ip firewall nat"):
        indices = [i for i, (_, cmd, _) in enumerate(steps) if cmd.startswith(path + " add ")]
        actual = [p.get("comment") for m, _, _, p in observed if m == path]
        target = [normalize(steps[i][1])[0][3]["comment"] for i in indices]
        if actual and actual != target:
            for i in indices:
                if states[i] == "same":
                    states[i] = "review"
    return states


def bundle(rows, row, snapshot, export, cable, issues, bound):
    steps = templates.build(row, [r["id"] for r in rows
                                  if r["role"] == "mesh" and r["id"] != row["id"]]) if row["role"] == "mesh" else []
    states = compare(steps, export.decode()) if export is not None else ["unknown"] * len(steps)
    header = "# fresh mesh DRAFT / IMPORT BLOCKED\n:error \"DRAFT - DO NOT IMPORT\"\n"
    forward, undo = [], []
    for (stage, cmd, rollback), status in zip(steps, states):
        forward.append(f"# [{stage}] {status} | {cmd}")
        if status == "missing" and rollback:
            undo.append(f"# [{stage}] verify created | {rollback}")
        elif status != "same":
            menu, verb, selector, params = normalize(cmd)[0]
            reference = params.get("comment", " ".join(selector))
            fields = ", ".join(sorted(params))
            undo.append(f"# [{stage}] {status}: verify prior state, restore manually | "
                        f"{menu} {reference} ({fields})")
    if not steps:
        forward.append("# Candidate only. Verify model, ports, driver and role before design.")
    files = {"plan.rsc": header + "\n".join(forward) + "\n",
             "rollback.rsc": header + "\n".join(reversed(undo)) + "\n"}
    report = dict(node=row["id"], role=row["role"], apply=False, registry_bound=bound,
                  management_port=cable, checks=issues, changes=dict(Counter(states)),
                  inventory_sha256=digest(json.dumps(rows, sort_keys=True).encode()),
                  snapshot_sha256=digest(snapshot), export_sha256=None if export is None else digest(export),
                  files={k: digest(v.encode()) for k, v in files.items()})
    files["manifest.json"] = json.dumps(report, sort_keys=True, ensure_ascii=False, indent=2) + "\n"
    return digest(files["manifest.json"].encode()), files


def save(base, fingerprint, files):
    root = private_dir(base)
    target = root / fingerprint
    if not target.exists():
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            for name, content in files.items():
                (Path(tmp) / name).write_bytes(content.encode())
            Path(tmp).rename(target)
    if target.is_symlink() or any((target / name).is_symlink() or
                                  (target / name).read_bytes() != data.encode()
                                  for name, data in files.items()):
        raise ValueError("Пакет изменён")
    return target
