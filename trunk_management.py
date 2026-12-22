"""Temporary cable access for the three-board RSTP migration."""
TAG = 'FM-trunk-maint'
HOST = '10.77.35.2'
ORIGINAL = '10.77.33.2/32'


def plan(n):
    if n not in (2, 3):
        raise ValueError('Only the two remote nodes have maintenance ports')
    ip = f'10.77.35.{10+n}'
    port = f'[find where interface=ether4 and mesh=field-l2 and comment=FIELD-{n:02}-lan-ether4]'
    insert = f'place-before=[find where comment=FIELD-{n:02}-input and chain=input]'
    allow = (f'/ip firewall filter add chain=input action=accept comment={TAG} '
             f'in-interface=ether4 src-address={HOST}/32 dst-address={ip}/32 ')
    add = [
        f'/interface mesh port disable {port}',
        allow + f'protocol=tcp dst-port=22 {insert}',
        allow + f'protocol=icmp icmp-options=8:0 {insert}',
        f'/ip address add interface=ether4 address={ip}/24 comment={TAG}',
        f'/ip service set ssh available-from={ORIGINAL},{HOST}/32',
    ]
    # Restoring the mesh port requires physically disconnecting the maintenance cable.
    restore = [
        f'/ip service set ssh available-from={ORIGINAL}',
        f'/ip address remove [find where interface=ether4 and comment={TAG} and address={ip}/24]',
        f'/ip firewall filter remove [find where chain=input and comment={TAG} and in-interface=ether4]',
        f'/interface mesh port enable {port}',
    ]
    return add, restore
