"""Резервная выдача адресов для изолированного FIELD-02 в прямой паре."""

import re

SERVER = "fresh-island02"
WATCH = "fresh-watch02"
RANGES = "10.77.33.3-10.77.33.10,10.77.33.250-10.77.33.254"
WAIT = 25


def step(ticks, *, link1, link2, wds, ready=True):
    """Счётчик последовательных проверок, разрешение выдачи."""
    if not ready or link1 or link2 or wds:
        return 0, False
    ticks = min(ticks + 1, WAIT)
    return ticks, ticks == WAIT


SCRIPT = "fresh-solo-check"


def watch():
    return f"/system script run {SCRIPT}"


def checker():
    # Состояние хранится только в пределах одного запуска.
    probe = (
        ':do { :set alone (([/system resource get uptime] >= 10s) && '
        '(![/interface ethernet get ether1 running]) && '
        '(![/interface ethernet get ether2 running]) && '
        '([:len [/interface wireless wds find where running=yes]] = 0) && '
        '([:len [/interface mesh port find where mesh=field-l2 and dynamic=yes]] = 0) && '
        '([:len [/ip address find where interface=field-l2 and address="10.77.33.12/24" and disabled=no]] = 1)) '
        '} on-error={ :set alone false }'
    )
    return "; ".join([
        f':if ([:len [/system script job find where script="{SCRIPT}"]] > 1) do={{ :return false }}',
        f':local srv [/ip dhcp-server find where name={SERVER} and interface=field-l2 and comment="FIELD-02-island"]',
        ':if ([:len $srv] != 1) do={ :error "fresh island server" }',
        ':local alone false',
        probe,
        ':if (!$alone) do={ :if (![/ip dhcp-server get $srv disabled]) do={ /ip dhcp-server disable $srv }; :return false }',
        ':if (![/ip dhcp-server get $srv disabled]) do={ :return true }',
        f':for fmIndex from=2 to={WAIT} do={{ :delay 1s; ' + probe +
        '; :if (!$alone) do={ :return false } }',
        '/ip dhcp-server enable $srv',
    ])


def script_command():
    return f'/system script add name={SCRIPT} policy=read,write comment=FIELD-02-island-check source={{ {checker()} }}'


def plan(engineer):
    if not re.fullmatch(r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}", engineer) or int(engineer[:2], 16) & 1 or engineer == "00:00:00:00:00:00":
        raise ValueError("Нужен MAC инженерного адаптера")
    dhcp = 'chain=field-in in-interface=field-l2 protocol=udp src-port=68 dst-port=67'
    dns = 'chain=field-in in-interface=field-l2 src-address=10.77.33.0/24 dst-address=10.77.33.12 dst-port=53'
    return [
        f'/ip pool add name={SERVER} ranges={RANGES}',
        '/ip dhcp-server network add address=10.77.33.0/24 gateway=10.77.33.12 dns-server=10.77.33.12 comment=FIELD-02-island-net',
        f'/ip dhcp-server add name={SERVER} interface=field-l2 address-pool={SERVER} lease-time=5m authoritative=no conflict-detection=yes disabled=yes comment=FIELD-02-island',
        f'/ip dhcp-server lease add address=10.77.33.2 mac-address={engineer} server={SERVER} comment=FIELD-02-island-engineer',
        f'/ip firewall filter add {dhcp} action=accept comment=FIELD-02-island-dhcp place-before=[find where comment="FIELD-02-invalid"]',
        *(f'/ip firewall filter add {dns} protocol={proto} action=accept comment=FIELD-02-island-{proto} place-before=[find where comment="FIELD-02-deny"]'
          for proto in ("udp", "tcp")),
        '/ip dns set allow-remote-requests=yes',
        script_command(),
        f'/system scheduler add name={WATCH} interval=1s start-time=startup policy=read,write disabled=yes comment=FIELD-02-island-watch on-event={{ {watch()} }}',
        f'/system scheduler enable [find where name="{WATCH}"]',
    ]
