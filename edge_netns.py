"""Linux-стенд модели ETH5. Запускать через sudo python3 edge_netns.py."""
import os
import subprocess as sp
import tempfile
import time
from contextlib import ExitStack
from edge_auto import Controller, cycle
from edge_lab import CHECKS, MORE


def run(*args):
    return sp.check_output(args, text=True).strip()


def child(stack, *args):
    process = sp.Popen(args)
    stack.callback(process.wait)
    stack.callback(process.terminate)
    return process


def endpoint(stack, name, bridge, address):
    proc = child(stack, "unshare", "-n", "sleep", "120")
    pid = str(proc.pid)
    for _ in range(100):
        if not os.path.samefile(f"/proc/{pid}/ns/net", "/proc/self/ns/net"):
            break
        time.sleep(.01)
    else:
        raise RuntimeError("Не создано сетевое пространство")
    ns = ["nsenter", "-t", pid, "-n"]
    run("ip", "link", "add", "name", name, "type", "veth", "peer", "name", "eth0", "netns", pid)
    run("ip", "link", "set", name, "master", bridge, "up")
    run(*ns, "ip", "addr", "add", address + "/24", "dev", "eth0")
    run(*ns, "ip", "link", "set", "eth0", "up")
    return ns


def server(stack, ns, prefix, tmp):
    proc = child(stack, *ns, "dnsmasq", "-k", "-C", "/dev/null", "-p", "0",
                 "--interface=eth0", "--bind-interfaces", "--no-resolv",
                 "--no-ping", "--pid-file=", "--dhcp-leasefile=" + tmp + "/" + prefix,
                 "--dhcp-range=" + prefix + ".100," + prefix + ".110,5m")
    time.sleep(.15)
    if proc.poll() is not None:
        raise RuntimeError("Ошибка запуска dnsmasq")
    return proc


def check(client, expected, outside=False):
    if not outside:
        run(*client, "ping", "-c", "1", "-W", "1", "10.99.0.4")
    reply = sp.run([*client, "busybox", "udhcpc", "-i", "eth0", "-s", "/bin/true",
                    "-B", "-nq", "-t", "2", "-T", "1"], text=True,
                   stdout=sp.PIPE, stderr=sp.STDOUT, timeout=6)
    if expected is None:
        ok = reply.returncode == 1 and "no lease" in reply.stdout.lower()
    else:
        ok = reply.returncode == 0 and "lease of " + expected + "." in reply.stdout.lower()
    if not ok:
        raise RuntimeError(reply.stdout)
    print("DHCP", expected or "нет ответа", "outside" if outside else "static ping OK", flush=True)


def lab(stack):
    interfaces = run("ip", "-o", "link").splitlines()
    if len(interfaces) != 1 or interfaces[0].split(": ")[1] != "lo":
        raise RuntimeError("Нужно пустое сетевое пространство unshare -n")
    tmp = stack.enter_context(tempfile.TemporaryDirectory())
    for br in ("node1", "node2", "outside"):
        run("ip", "link", "add", "name", br, "type", "bridge")
        run("ip", "link", "set", br, "up")
    for left, right, a, b in (("radio1", "radio2", "node1", "node2"),
                              ("wan1", "up1", "node1", "outside"),
                              ("wan2", "up2", "node2", "outside")):
        run("ip", "link", "add", "name", left, "type", "veth", "peer", "name", right)
        run("ip", "link", "set", right, "master", b, "up")
        if left == "radio1":
            run("ip", "link", "set", left, "master", a, "up")
    client = endpoint(stack, "port3", "node2", "10.99.0.3")
    endpoint(stack, "port4", "node1", "10.99.0.4")
    local = endpoint(stack, "primary", "node1", "10.77.33.1")
    external = endpoint(stack, "provider", "outside", "192.0.2.1")
    observer = endpoint(stack, "testwan", "outside", "192.0.2.2")
    local_proc = server(stack, local, "10.77.33", tmp)
    check(observer, None, outside=True)
    upstream = server(stack, external, "192.0.2", tmp)
    class Linux:
        def read_pair(self):
            pair = {}
            for n in (1, 2):
                data = dict.fromkeys([*CHECKS, *MORE], 0)
                port = run("ip", "-o", "link", "show", "dev", f"wan{n}")
                opened = int(f"master node{n} " in port)
                data.update(wan_link=int("LOWER_UP" in port), mesh5=opened, active5=opened,
                            ap=1, lan3=1, lan4=1, wds=1, dynamic=int(n == 2), radio_port=int(n == 1))
                pair[n] = data
            if local_proc and local_proc.poll() is None:
                pair[1].update(dhcp=1, primary=1, gateway=1, dns=1)
            return pair

        def apply(self, step):
            nonlocal local_proc
            if step.action == "isolate":
                for i in (1, 2):
                    run("ip", "link", "set", f"wan{i}", "nomaster")
            if step.action in ("isolate", "quiet") and local_proc:
                local_proc.terminate()
                local_proc.wait()
                local_proc = None
            elif step.action == "open":
                run("ip", "link", "set", f"wan{step.node}", "master", f"node{step.node}")
            elif step.action == "start":
                local_proc = server(stack, local, "10.77.33", tmp)

    controller, driver = Controller(trusted=(1, 2)), Linux()
    for links, goal, expected in [
            ((False, False), "local", "10.77.33"),
            ((True, False), "external", "192.0.2"),
            ((True, True), "isolate", None),
            ((False, True), "external", "192.0.2"),
            ((False, True), "external", None),
            ((False, False), "wait", None),
            ((False, False), "local", "10.77.33")]:
        if links == (False, True) and expected is None:
            upstream.terminate()
            upstream.wait()
        for i, link in enumerate(links, 1):
            run("ip", "link", "set", f"wan{i}", "up" if link else "down")
        start = time.monotonic()
        while True:
            step = cycle(controller, driver)
            if step.action == goal:
                print(links, step, round(time.monotonic()-start, 2), flush=True)
                break
            if time.monotonic() - start > 15:
                raise RuntimeError("Переход не завершён")
            time.sleep(.2)
        check(client, expected)
    check(observer, None, outside=True)


if __name__ == "__main__":
    os.unshare(os.CLONE_NEWNET)
    with ExitStack() as stack:
        lab(stack)
