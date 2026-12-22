"""Радиотреугольник HWMP+. Единственный проводной транспорт 01–02."""
import re
import pair_transport as pair


def step(state, third):
    """Приоритет проводного пути. Значение third означает включённый порт 01–03."""
    if third and (state.link1 or state.link2 or not state.off1 or not state.off2):
        return "third off"
    cmd = pair.action(state)
    if cmd is None and not third and state.radio and state.off1 and state.off2:
        return "third on"
    return cmd


def _guard(tree):
    # Каждая итерация меняет либо ветвь 03, либо путь 01–02.
    wire = '($link1 || $link2 || (!$off1) || (!$off2))'
    port = (':local fmThird [/interface mesh port find where mesh=field-l2 and comment="FIELD-01-star-03"]; '
            ':if ([:len $fmThird] != 1) do={ :error "FM third count" }; '
            ':if ([/interface mesh port get $fmThird interface] != "fresh-wds03") do={ :error "FM third binding" }; '
            ':local fmThirdOff [/interface mesh port get $fmThird disabled]; ')
    return (port +
            ':if ((!$fmThirdOff) && ' + wire + ') do={ /interface mesh port disable $fmThird } else={ '
            ':if ($fmThirdOff && $radio && $off1 && $off2 && (!$link1) && (!$link2)) do={ '
            '/interface mesh port enable $fmThird } else={ ' + tree + ' } }')


def controller():
    return pair.rapid_body(reset_peer=True, guard=_guard)


def commands(node, peer=None):
    if type(node) is not int or node not in (1, 2, 3):
        raise ValueError("Неверный узел")
    if node == 1:
        return [f'/system scheduler set {pair.NAME} on-event={{ {controller()} }}']
    if (not isinstance(peer, str) or not re.fullmatch(r'(?:[0-9A-F]{2}:){5}[0-9A-F]{2}', peer)
            or int(peer[:2], 16) & 1 or peer == '00:00:00:00:00:00'):
        raise ValueError("Неверный MAC соседа")
    tag = f'FIELD-0{node}-transport'
    other = 5-node
    lines = [
        f'/interface wireless access-list add interface=wlan1 mac-address={peer} authentication=yes forwarding=no comment={tag}-access-0{other}',
        f'/interface wireless connect-list add interface=wlan1 mac-address={peer} connect=yes security-profile=field-transit comment={tag}-connect-0{other}']
    if node == 3:
        lines.extend([
            f'/interface wireless wds add name=fresh-wds02 master-interface=wlan1 wds-address={peer} disabled=yes',
            '/interface mesh port add interface=fresh-wds02 mesh=field-l2 path-cost=100 disabled=no comment=FIELD-03-triangle-02',
            '/interface wireless wds enable fresh-wds02'])
    return lines


def checks(n):
    import star_check
    spec = star_check.checks(n)
    spec['wds_count'] = (spec['wds_count'][0], '2')
    spec['mesh_wds'] = ('/interface mesh port print count-only where active-port-type=WDS and mesh=field-l2', '2')
    if n == 1:
        spec['scheduler'] = ('/system scheduler print count-only where name=fresh-pair-01-02 and !disabled and run-count>0', '1')
    if n == 3:
        spec['backup'] = ('/interface mesh port print count-only where interface=fresh-wds02 and comment=FIELD-03-triangle-02 and active-port-type=WDS', '1')
    return spec


def query(n):
    import edge_lab, edge_live
    base = edge_live.query() if n != 3 else edge_lab.probe()
    return '; '.join([base, *(cmd for cmd, _ in checks(n).values())])


def report(samples):
    from star_check import report as base_report
    return base_report(samples, profile=checks, triangle=True)
