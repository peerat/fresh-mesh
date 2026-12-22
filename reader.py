"""Чтение одной платы по доверенному соединению OpenSSH. Только POSIX."""
import ipaddress
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile


SECTIONS = {
    "resource": "/system resource",
    "routerboard": "/system routerboard",
    "packages": "/system package",
    "interfaces": "/interface",
    "ports": "/interface bridge port",
    "addresses": "/ip address",
    "servers": "/ip dhcp-server",
    "clients": "/ip dhcp-client",
    "pools": "/ip pool",
    "ethernet": "/interface ethernet",
    "filters": "/ip firewall filter",
    "nat": "/ip firewall nat",
    "ipv6filters": "/ipv6 firewall filter",
    "leases": "/ip dhcp-server lease",
}


def _query():
    lines = []
    for name, menu in SECTIONS.items():
        suffix = "" if name in ("resource", "routerboard") else " terse without-paging"
        lines.extend([f':put "==={name}==="', f"{menu} print{suffix}"])
    lines.append(':put "===end==="')
    return "; ".join(lines)


def _validate(raw):
    text = raw.decode("utf-8", errors="replace")
    markers = [line.strip() for line in text.splitlines() if line.strip().startswith("===")]
    if markers != [f"==={name}===" for name in (*SECTIONS, "end")] or re.search(
        r"failure:|bad command|syntax error|not enough permissions|expected end of command"
        r"|invalid value|no such item|input does not match|ambiguous value|^\s*error:",
        text, re.I | re.M
    ):
        raise ValueError("Ответ RouterOS неполон или содержит ошибку")
    for section, following, key in (
        ("resource", "routerboard", "version"),
        ("routerboard", "packages", "serial-number"),
    ):
        chunk = text.partition(f"==={section}===")[2].partition(f"==={following}===")[0]
        if not re.search(rf"^[ \t]*{key}:[ \t]*\S+", chunk, re.M):
            raise ValueError("Нет обязательных сведений о плате")


def private_dir(base):
    out = Path(base) / "private"
    out.mkdir(mode=0o700, exist_ok=True)
    info = out.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
            or info.st_mode & 0o077):
        raise ValueError("Нужен собственный каталог private с правами 0700")
    return out


def audit(host, user, base):
    ip = ipaddress.IPv4Address(host)
    if ip.is_multicast or ip.is_unspecified or ip.is_loopback or ip.is_reserved:
        raise ValueError("Укажи индивидуальный IPv4 платы")
    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,63}", user):
        raise ValueError("Недопустимый логин")
    out = private_dir(base)
    options = [
        "StrictHostKeyChecking=yes", "UpdateHostKeys=no", "VerifyHostKeyDNS=no",
        "ConnectTimeout=8", "ClearAllForwardings=yes", "ForwardAgent=no",
        "PermitLocalCommand=no", "ProxyCommand=none", "ControlPath=none",
        "CanonicalizeHostname=no", f"Hostname={ip}",
    ]
    args = ["ssh", "-T", "-x", "-n", *("-o" + option for option in options),
            f"{user}@{ip}", _query()]
    try:
        result = subprocess.run(args, capture_output=True, timeout=100, check=True)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        raise ValueError("SSH не завершён. Сверь маршрут, ключ хоста и права чтения") from None
    _validate(result.stdout)
    with tempfile.NamedTemporaryFile(dir=out, prefix=f"{ip}-", suffix=".txt",
                                     delete=False) as stream:
        path = Path(stream.name)
        try:
            stream.write(result.stdout)
            stream.flush()
            os.fsync(stream.fileno())
        except OSError:
            path.unlink(missing_ok=True)
            raise
    return path
