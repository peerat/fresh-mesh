"""Migration of the existing three-node wireless profile with empty trunks."""
import pair_transport

CLIENTS = (2, 3, 4)
TRUNKS = (1, 5)


def controller(restore=False):
    old = pair_transport.rapid_body(reset_peer=True)
    return old if restore else old.replace('ether2', 'ether5')


def changes(n, *, restore=False):
    if n not in (1, 2, 3):
        raise ValueError('Unknown board')
    prefix = f'FIELD-{n:02}'
    old = {2: f'{prefix}-transport-ether2', 5: 'FM-eth5'}
    new = {2: f'{prefix}-lan-ether2', 5: f'{prefix}-transport-ether5'}
    if restore:
        old, new = new, old
    commands = []
    job = '[find where name=fresh-pair-01-02 and comment=FIELD-01-pair]'
    if n == 1:
        commands.append('/system scheduler disable ' + job)
    for port in (5, 2):
        disabled = n != 2 and port == (2 if restore else 5)
        commands.append(
            f'/interface mesh port set [find where mesh=field-l2 and interface=ether{port} '
            f'and comment={old[port]}] comment={new[port]} disabled={"yes" if disabled else "no"}')
    if n == 1:
        commands.append(f'/system scheduler set {job} on-event={{ {controller(restore)} }} disabled=no')
    return commands
