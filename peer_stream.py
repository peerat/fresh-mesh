"""Непрерывная TCP-сессия между клиентами изолированного Linux-стенда."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from contextlib import ExitStack

from edge_netns import endpoint, run
from peer_netns import check, port

ADDRESS = ('192.0.2.3', 35003)
FRAME = 1024


def receive(sock):
    data = bytearray()
    while len(data) < FRAME:
        chunk = sock.recv(FRAME - len(data))
        check(chunk, 'TCP закрыт до конца блока')
        data.extend(chunk)
    return data


def server():
    with socket.socket() as listener:
        listener.bind(ADDRESS)
        listener.listen(1)
        print('ready', flush=True)
        conn, _ = listener.accept()
        with conn:
            while True:
                data = receive(conn)
                conn.sendall(data)
                if data == bytes(FRAME):
                    return


def client():
    with socket.create_connection(ADDRESS, timeout=35) as sock:
        for index in range(1, 2000):
            frame = index.to_bytes(4, 'big') + bytes(FRAME - 4)
            sock.sendall(frame)
            check(receive(sock) == frame, 'Нарушен порядок TCP')
            print(index, time.monotonic(), flush=True)
            if index % 10 == 0 and sys.stdin.readline().strip() != 'more':
                sock.sendall(bytes(FRAME))
                check(receive(sock) == bytes(FRAME), 'Нет последнего блока')
                return
            time.sleep(.1)


def lab(stack):
    check([r['ifname'] for r in json.loads(run('ip','-j','link'))] == ['lo'], 'Нужна изоляция')
    for n in (1, 2, 3):
        run('ip','link','add',f'b{n}','address',f'02:00:00:00:11:0{n}',
            'type','bridge','stp_state','1','forward_delay','200','hello_time','100',
            'ageing_time','1000','max_age','600','mcast_snooping','0')
        run('ip','link','set',f'b{n}','up')
    src = endpoint(stack, 'clientA', 'b2', '192.0.2.2')
    dst = endpoint(stack, 'clientB', 'b3', '192.0.2.3')
    for a,b in [(1,2),(1,3),(2,3)]:
        run('ip','link','add',port(a,b),'type','veth','peer','name',port(b,a))
        for i,j in ((a,b),(b,a)):
            run('ip','link','set',port(i,j),'master',f'b{i}','up')

    def launch(ns, role):
        p = subprocess.Popen([*ns,sys.executable,str(Path(__file__).resolve()),role],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE,text=True)
        stack.callback(p.wait)
        stack.callback(p.terminate)
        return p

    def paths():
        state = {p['ifname']:p['state'] for p in json.loads(run('bridge','-j','link'))}
        return [(a,b) for a,b in [(1,2),(1,3),(2,3)] if all(
            state[port(i,j)] == 'forwarding' for i,j in ((a,b),(b,a)))]

    time.sleep(7)
    normal = [(1,2),(1,3)]
    check(paths() == normal, 'Не сложилось исходное дерево')
    sink = launch(dst,'server')
    check(sink.stdout.readline().strip() == 'ready','Нет сервера')
    source = launch(src,'client')
    last = None
    number = 0
    for stage, action, expected in [('start',None,normal),('loss','down',[(2,3)]),('return','up',normal)]:
        if action:
            for peer in (2,3):
                run('ip','link','set',port(1,peer),action)
        start = time.monotonic()
        intervals = []
        while True:
            if number:
                source.stdin.write('more\n')
                source.stdin.flush()
            for _ in range(10):
                seq,stamp = source.stdout.readline().split()
                number += 1
                check(int(seq)==number,'Нарушен порядок блоков')
                if last is not None:
                    intervals.append(float(stamp)-last)
                last = float(stamp)
            if time.monotonic()-start >= 8 and paths() == expected:
                break
            check(time.monotonic()-start < 30,'Неверный путь')
        print(stage, expected, 'блоков всего',number,'макс. интервал, с',round(max(intervals),3),flush=True)
    source.stdin.write('stop\n')
    source.stdin.flush()
    check(source.wait(timeout=5)==sink.wait(timeout=5)==0,'Ошибка TCP')


if __name__ == '__main__':
    if len(sys.argv) == 1:
        os.unshare(os.CLONE_NEWNET)
        with ExitStack() as stack:
            lab(stack)
    elif os.stat('/proc/self/ns/net') == os.stat('/proc/1/ns/net'):
        raise SystemExit('Только изолированный стенд')
    else:
        {'server':server, 'client':client}[sys.argv[1]]()
