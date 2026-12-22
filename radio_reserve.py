"""FIELD-03 выбирает один путь. Ветка 01–02 управляется отдельно."""
from dataclasses import dataclass

NAME = 'fresh-radio03'
TAG = 'FM-radio03-v1'


@dataclass(frozen=True)
class Radio:
    primary: bool  # порт mesh 03–01 разрешён
    backup: bool   # интерфейс WDS 03–02 разрешён
    heard: bool    # WDS 03–01 running


# Одна операция за такт. Закрытие всегда раньше открытия.
RULES = (
    ('backup_off', 'backup', 'primary'),
    ('backup_off', 'backup', 'heard'),
    ('primary_off', 'primary', '!heard'),
    ('primary_on', '!primary', '!backup', 'heard'),
    ('backup_on', '!primary', '!backup', '!heard'),
)
OPS = {
    'backup_off': '/interface wireless wds disable fresh-wds02',
    'primary_off': '/interface mesh port disable $fmDirect',
    'primary_on': '/interface mesh port enable $fmDirect',
    'backup_on': '/interface wireless wds enable fresh-wds02',
}


def action(state):
    for op, *terms in RULES:
        if all(getattr(state, t.lstrip('!')) == (not t.startswith('!')) for t in terms):
            return op


def body():
    refs = {'primary': '$fmMain', 'backup': '$fmAlt', 'heard': '$fmUp'}
    tree = ':put ""'
    for op, *terms in reversed(RULES):
        cond = ' && '.join(('!' if t.startswith('!') else '') + refs[t.lstrip('!')] for t in terms)
        tree = f':if ({cond}) do={{ {OPS[op]} }} else={{ {tree} }}'
    return '; '.join([
        ':if ([/system resource get uptime] < 20s) do={ :return false }',
        ':local fmDirect [/interface mesh port find where mesh=field-l2 and comment="FIELD-03-star-01"]',
        ':local fmOther [/interface mesh port find where mesh=field-l2 and comment="FIELD-03-triangle-02"]',
        ':if (([:len $fmDirect] != 1) || ([:len $fmOther] != 1)) do={ :error "FM03 ports" }',
        ':if (([/interface mesh port get $fmDirect interface] != "fresh-wds01") || '
        '([/interface mesh port get $fmOther interface] != "fresh-wds02") || '
        '([/interface wireless get wlan1 wds-default-bridge] != "none") || '
        '([/interface wireless get wlan1 wds-mode] != "static-mesh")) do={ :error "FM03 binding" }',
        ':local fmMain (![/interface mesh port get $fmDirect disabled])',
        ':local fmAlt (![/interface wireless wds get fresh-wds02 disabled])',
        ':local fmUp [/interface wireless wds get fresh-wds01 running]',
        tree])


def install():
    return [f'/system scheduler add name={NAME} comment={TAG} interval=1s start-time=startup '
            'policy=read,write disabled=yes on-event={ ' + body() + ' }',
            f'/system scheduler enable {NAME}']


def checks(n):
    from star_check import checks as star
    spec = star(n)
    spec['forwarding_wds'] = ('/interface mesh port print count-only where mesh=field-l2 and active-port-type=WDS', '2' if n == 1 else '1')
    if n == 3:
        spec.update({
            'task': (f'/system scheduler print count-only where name={NAME} and comment={TAG} and run-count>0 and !disabled', '1'),
            'standby': ('/interface wireless wds print count-only where name=fresh-wds02 and disabled=yes', '1'),
            'backup_port': ('/interface mesh port print count-only where mesh=field-l2 and interface=fresh-wds02 and comment=FIELD-03-triangle-02 and !disabled', '1'),
        })
    return spec


def query(n):
    import edge_lab, edge_live
    return '; '.join([edge_live.query() if n != 3 else edge_lab.probe(),
                      *(cmd for cmd, _ in checks(n).values())])


def report(samples):
    from star_check import report as star
    result = star(samples, profile=checks)
    if not result['issues']:
        result['mode'] = 'radio-reserve-ready'
    return result
