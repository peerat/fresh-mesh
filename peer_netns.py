"""Изолированный тест клиентского L2 через Linux STP. Не эмулятор RouterOS/RSTP."""
import json
import os
import subprocess
import time
from contextlib import ExitStack

from edge_netns import run, endpoint


def check(test, message):
    if not test:
        raise RuntimeError(message)


def port(a, b):
    return f'p{a}to{b}'


def forest(nodes, edges, trees):
    """Количество портов само по себе не исключает цикл в отдельном сегменте."""
    components = {n: n for n in nodes}
    for a,b in edges:
        left, right = components[a], components[b]
        if left == right:
            return False
        for n in nodes:
            if components[n] == right:
                components[n] = left
    return len(set(components.values())) == trees


def lab(stack):
    check([r['ifname'] for r in json.loads(run('ip','-j','link'))] == ['lo'], 'Нужно отдельное пространство')
    # Все MAC клиентских интерфейсов сохраняются на протяжении опыта.
    nodes = [7, 1, 9, 4, 6]
    links = [(7, 1), (1, 9), (9, 7), (9, 4), (4, 6), (6, 7)]
    for n in nodes:
        br = f'b{n}'
        run('ip','link','add',br,'address',f'02:00:00:00:00:{n:02x}',
            'type','bridge','stp_state','1','forward_delay','200','hello_time','100',
            'ageing_time','1000','max_age','600','mcast_snooping','0')
        run('ip','link','set',br,'up')
    src = endpoint(stack, 'clientA', 'b1', '192.0.2.1')
    dst = endpoint(stack, 'clientB', 'b6', '192.0.2.6')
    for a,b in links:
        run('ip','link','add',port(a,b),'type','veth','peer','name',port(b,a))
        for i,j in ((a,b),(b,a)):
            run('ip','link','set',port(i,j),'master',f'b{i}','up')

    def state(label, expected, trees):
        started = time.monotonic()
        deadline = started+19
        consecutive = 0
        while time.monotonic() < deadline:
            info = {p['ifname']:p['state'] for p in json.loads(run('bridge','-j','link'))}
            active = [(a,b) for a,b in links if all(info[port(x,y)]=='forwarding' for x,y in ((a,b),(b,a)))]
            settled = forest(nodes,active,trees) and not any(s in ('listening','learning') for s in info.values())
            consecutive = consecutive+1 if settled else 0
            if consecutive >= 3:
                if not expected:
                    break
                probe = subprocess.run([*src,'ping','-c','1','-W','1','192.0.2.6'],
                                       capture_output=True,timeout=3)
                if probe.returncode == 0:
                    break
            time.sleep(.3)
        else:
            print(info,active,flush=True)
            raise RuntimeError(f'{label} STP или клиентский путь не восстановился')
        print(label,'до проверки, с',round(time.monotonic()-started,2),flush=True)
        for ns,target in [(src,'192.0.2.6'),(dst,'192.0.2.1')]:
            r = subprocess.run([*ns,'ping','-n','-c','5','-i','0.2','-W','1',target],
                               capture_output=True,text=True,timeout=6,env={**os.environ,'LC_ALL':'C'})
            check(r.returncode == (0 if expected else 1) and 'DUP!' not in r.stdout and
                  ('5 received' if expected else '0 received') in r.stdout, f'{label} проверка клиента {r.stdout[-240:]}')
        print(label, 'forwarding', active, 'clients', '5/5 both' if expected else 'isolated', flush=True)
        return active

    initial = state('start',True,1)
    # Оборвать действующую ветвь именно у клиента, независимо от выбора STP.
    a,b = next((i,j) for i,j in initial if 1 in (i,j))
    run('ip','link','set',port(a,b),'down')
    state('loss',True,1)
    run('ip','link','set',port(a,b),'up')
    state('return',True,1)
    for peer in (7,9):
        run('ip','link','set',port(1,peer),'down')
    state('split',False,2)
    for peer in (7,9):
        run('ip','link','set',port(1,peer),'up')
    state('merge',True,1)


if __name__ == '__main__':
    os.unshare(os.CLONE_NEWNET)
    with ExitStack() as stack:
        lab(stack)
