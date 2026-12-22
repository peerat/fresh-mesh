"""Миграция существующей пары с прежней схемы. Не импортировать без сверки."""
import island
import pair_transport as transport


def commands(node):
    if node not in (1, 2):
        raise ValueError("Только проверенная пара")
    tag = f"FIELD-{node:02}"
    name = transport.NAME if node == 1 else island.WATCH
    changes = [
        f"/system scheduler disable {name}",
        f'/interface mesh port remove [find where interface=ether5 and comment="{tag}-transport-ether5"]',
        f'/interface mesh port set [find where interface=ether2 and comment="{tag}-lan-ether2"] comment={tag}-transport-ether2 disabled={"yes" if node == 1 else "no"}',
    ]
    for label, direction in (("wan-dhcp", "in"), ("wan-drop", "in"), ("return", "in"),
                             ("out", "out"), ("no-offer", "out")):
        changes.append(f'/ip firewall filter set [find where comment="{tag}-{label}" and {direction}-interface=ether4] {direction}-interface=ether5')
    changes += [
        '/ip firewall nat set [find where action=masquerade and out-interface=ether4] out-interface=ether5',
        '/interface list member set [find where list=WAN and interface=ether4] interface=ether5',
        '/ip dhcp-client set [find where interface=ether4] interface=ether5',
        f'/interface mesh port add mesh=field-l2 interface=ether4 path-cost=10 comment={tag}-lan-ether4',
    ]
    if node == 1:
        changes.append(f'/system scheduler set {name} on-event={{ {transport.rapid_body(reset_peer=True)} }}')
    else:
        changes.append(f'/system script set {island.SCRIPT} source={{ {island.checker()} }}')
    return changes + [f"/system scheduler enable {name}"]
