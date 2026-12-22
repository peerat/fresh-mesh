"""Одноразовый источник синтетической нагрузки для трёх плат в отдельном netns."""
import ipaddress
import json
import os
import secrets
import socket
import sys
import time

NODES = tuple(f'10.77.33.{n}' for n in (11,12,13))
SIZE = 8 * 1024 * 1024
SIZES = (SIZE, SIZE // 4)


def rate(size, nanos):
    if size not in SIZES or type(nanos) is not int or nanos <= 0:
        raise ValueError('Неверный размер или время')
    return round(size * 8000 / nanos, 2)


def fetch(addr, port, token):
    if (ipaddress.IPv4Address(addr) not in ipaddress.ip_network('10.77.33.0/24')
            or int(addr.split('.')[-1]) not in range(100, 250)
            or not 1024 <= port <= 65535 or len(token) != 32
            or any(c not in '0123456789abcdef' for c in token)):
        raise ValueError('Ожидался тестовый клиент')
    return (f':local t [:timestamp]; :local r [/tool fetch url="http://{addr}:{port}/{token}" '
            'output=none http-max-redirect-count=0 duration=24s as-value]; '
            ':put ($r->"status"); :put [:tonsec ([:timestamp] - $t)]')


def serve(addr, netns, size=SIZE):
    if size not in SIZES:
        raise ValueError("Размер блока не поддерживается")
    if os.stat('/proc/self/ns/net').st_ino != netns or set(
            name for _,name in socket.if_nameindex()) != {'lo','freshprobe'}:
        raise RuntimeError('Нужен изолированный клиент freshprobe')
    token = secrets.token_hex(16)
    data = os.urandom(65536)
    with socket.socket() as sock:
        sock.bind((addr,0))
        port = sock.getsockname()[1]
        fetch(addr,port,token)
        sock.listen(3)
        print(json.dumps([addr,port,token]),flush=True)
        deadline = time.monotonic()+180
        remaining = {n:3 for n in NODES}
        while any(remaining.values()) and time.monotonic()<deadline:
            sock.settimeout(max(.1, deadline-time.monotonic()))
            conn,(peer,_) = sock.accept()
            with conn:
                if remaining.get(peer,0)==0:
                    continue
                conn.settimeout(3)
                request = conn.makefile('rb')
                with request:
                    line = request.readline(512).split()
                    for _ in range(32):
                        if request.readline(512) == b'\r\n':
                            break
                    else:
                        continue
                if line[:2] != [b'GET',('/'+token).encode()]:
                    continue
                conn.settimeout(24)
                conn.sendall(f'HTTP/1.0 200 OK\r\nContent-Type: application/octet-stream\r\nContent-Length: {size}\r\nConnection: close\r\n\r\n'.encode())
                for _ in range(size//len(data)):
                    conn.sendall(data)
                remaining[peer] -= 1
                print(json.dumps([peer,size]),flush=True)


if __name__ == '__main__':
    serve(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]) if len(sys.argv)>3 else SIZE)
