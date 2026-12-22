"""Изолированный профиль FIELD-01 ↔ FIELD-02. Генератор RouterOS без записи по SSH."""
from dataclasses import dataclass

NAME = "fresh-pair-01-02"


@dataclass(frozen=True)
class State:
    link1: bool
    link2: bool
    off1: bool
    off2: bool
    radio: bool  # wlan1 wds-default-bridge=field-l2
    joined: bool  # ещё есть динамический порт


# Общая таблица для симулятора и генератора. Первая подходящая строка побеждает.
# При двух линках сохраняем работающий путь. При равенстве выбираем ETH1.
RULES = [
    ("radio off", "radio", "link1"),
    ("radio off", "radio", "link2"),
    ("1 off", "!off1", "radio"),
    ("2 off", "!off2", "radio"),
    ("1 off", "!off1", "joined"),
    ("2 off", "!off2", "joined"),
    ("1 off", "!off1", "!link1"),
    ("2 off", "!off2", "!link2"),
    ("2 off", "!off1", "!off2"),
    ("1 on", "off1", "off2", "!radio", "!joined", "link1"),
    ("2 on", "off1", "off2", "!radio", "!joined", "link2"),
    ("radio on", "off1", "off2", "!link1", "!link2", "!radio", "!joined"),
]
COMMANDS = {
    "radio off": "/interface wireless set wlan1 wds-default-bridge=none",
    "radio on": "/interface wireless set wlan1 wds-default-bridge=field-l2",
    "1 on": "/interface mesh port enable $fmOne",
    "1 off": "/interface mesh port disable $fmOne",
    "2 on": "/interface mesh port enable $fmTwo",
    "2 off": "/interface mesh port disable $fmTwo",
}


def action(state):
    for result, *terms in RULES:
        if all(getattr(state, t.lstrip("!")) != t.startswith("!") for t in terms):
            return result
    return None


def _parts(standby, rapid):
    lines = [
        ':local fmOne [/interface mesh port find where mesh=field-l2 and interface=ether1 and comment="FIELD-01-transport-ether1"]',
        ':local fmTwo [/interface mesh port find where mesh=field-l2 and interface=ether2 and comment="FIELD-01-transport-ether2"]',
        ':if (([:len $fmOne] != 1) || ([:len $fmTwo] != 1)) do={ :error "fresh pair ports" }',
        ':local fmBridge [/interface wireless get wlan1 wds-default-bridge]',
        ':if (($fmBridge != "none") && ($fmBridge != "field-l2")) do={ :error "fresh pair bridge" }',
        ':local link1 [/interface ethernet get ether1 running]',
        ':local link2 [/interface ethernet get ether2 running]',
        ':local off1 [/interface mesh port get $fmOne disabled]',
        ':local off2 [/interface mesh port get $fmTwo disabled]',
        ':local radio ($fmBridge = "field-l2")',
        ':local joined ([:len [/interface mesh port find where mesh=field-l2 and dynamic=yes]] > 0)',
    ]
    commands = COMMANDS
    if standby:
        lines[3:5] = [
            ':local fmWds [/interface mesh port find where mesh=field-l2 and interface=fresh-wds02 and comment="FIELD-01-standby"]',
            ':if ([:len $fmWds] != 1) do={ :error "fresh standby port" }',
            ':if ([/interface wireless get wlan1 wds-default-bridge] != "none") do={ :error "fresh standby bridge" }',
        ]
        lines[-2] = ':local radio (![/interface mesh port get $fmWds disabled])'
        commands = {**COMMANDS, "radio on": "/interface mesh port enable $fmWds",
                    "radio off": "/interface mesh port disable $fmWds"}
    if rapid:
        commands = commands.copy()
        for key in ("1 off", "2 off"):
            commands[key] += "; :set fmAgain true"
        if standby:
            # При отключённом WDS фильтр по interface может временно
            # не находить порт. Сверяем привязку отдельно перед записью.
            lines[3] = ':local fmWds [/interface mesh port find where mesh=field-l2 and comment="FIELD-01-standby"]'
            lines[4] = (':if ([:len $fmWds] != 1) do={ :error "fresh standby count" }; '
                        ':if ([/interface mesh port get $fmWds interface] != "fresh-wds02") do={ :error "fresh standby binding" }')
            # Разрываем старую регистрацию только после изоляции порта.
            commands["radio off"] += "; /interface wireless wds disable fresh-wds02"
            lines.insert(-1, ':if ((!$radio) && ([/interface wireless wds get fresh-wds02 disabled] = true)) do={ /interface wireless wds enable fresh-wds02 }')
        else:
            commands["radio off"] += "; :set fmAgain true"
    tree = ':put ""'
    for result, *terms in reversed(RULES):
        condition = " && ".join(("!" if t.startswith("!") else "") + "$" + t.lstrip("!") for t in terms)
        tree = f":if ({condition}) do={{ {commands[result]} }} else={{ {tree} }}"
    return lines[:2], lines[2], lines[3:] + [tree]


def body(*, standby=False):
    ports, guard, operations = _parts(standby, False)
    return "; ".join(ports + [guard] + operations)


def schedule():
    return (f"/system scheduler add name={NAME} interval=1s start-time=startup "
            "policy=read,write disabled=yes comment=FIELD-01-pair "
            "on-event={ " + body() + " }")


def rapid_body(*, reset_peer=False, guard=None):
    """Повторная проверка после отключения пути в рамках одного запуска."""
    # До загрузки wireless/mesh записи портов могут быть ещё недоступны.
    ready = ('([:len $fmOne] = 1) && ([:len $fmTwo] = 1) && '
             '([:len [/interface wireless find where name=wlan1]] = 1)')
    # Второй проход заново считывает все признаки. При ошибке первого
    # RouterOS прерывает выполнение, а не включает альтернативный путь.
    ports, _, actions = _parts(reset_peer, True)
    if guard is not None:
        if not reset_peer:
            raise ValueError("Нужен статический WDS")
        actions[-1] = guard(actions[-1])
    operations = "; ".join(actions)
    return (':local fmAge [/system resource get uptime]; '
            ':if ($fmAge >= 15s) do={ ' + "; ".join(ports) + "; " +
            ':if (' + ready + ') do={ :local fmAgain true; '
            ':for fmPass from=1 to=2 do={ :if ($fmAgain) do={ '
            ':set fmAgain false; ' + operations +
            ' } } } else={ :if ($fmAge >= 1m) do={ :error "fresh pair ports" } } }')
