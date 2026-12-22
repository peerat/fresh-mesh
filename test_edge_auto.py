import unittest
from edge_auto import Controller, Step, commands, cycle, rollback
from test_edge_lab import state


def pair(a=0, b=0):
    return {1: state(a), 2: state(b) | dict(dynamic=1)}


class Auto(unittest.TestCase):
    def test_handoff(self):
        c = Controller(trusted=(1, 2))
        for n in (1, 2):
            s = pair()
            s[n]["wan_link"] = 1
            s[1]["dhcp"] = s[1]["primary"] = 1
            self.assertEqual(c.observe(s, 0), Step("quiet"))
            s[1]["dhcp"] = s[1]["primary"] = 0
            self.assertEqual(c.observe(s, 1), Step("wait"))
            self.assertEqual(c.observe(s, 3), Step("open", n))
            s[n].update(active5=1, mesh5=1)
            self.assertEqual(c.observe(s, 4), Step("external", n))
            s[n]["wan_link"] = 0
            self.assertEqual(c.observe(s, 5), Step("isolate"))

    def test_empty(self):
        c = Controller(trusted=(1, 2))
        s = pair()
        for t in range(10):
            self.assertEqual(c.observe(s, t), Step("wait"))
        self.assertEqual(c.observe(s, 10), Step("start", 1))
        s[1].update(dhcp=1, primary=1, gateway=1, dns=1)
        self.assertEqual(c.observe(s, 11), Step("local", 1))
        s[2]["watch"] = 1
        self.assertEqual(c.observe(s, 12), Step("quiet"))

    def test_reset(self):
        c = Controller(trusted=(1, 2))
        for t, s in enumerate([pair(1), pair(0, 1), pair(1), pair(0, 1)]):
            self.assertEqual(c.observe(s, t), Step("wait"))
        self.assertEqual(c.observe(pair(0, 1), 10), Step("wait"))
        self.assertEqual(c.observe(pair(0, 1), 10), Step("isolate"))
        for bad in ({}, pair(1, 1), {1: state()}, pair(1) | {2: state()}):
            self.assertEqual(c.observe(bad, 11), Step("isolate"))
        for k in ("job", "ra", "relay", "dhcp6"):
            s = pair()
            s[2][k] = 1
            self.assertEqual(c.observe(s, 12), Step("isolate"))
        self.assertEqual(c.tick(lambda: pair(1), clock=iter([1, 6]).__next__), Step("isolate"))

    def test_failed_write(self):
        class Broken:
            log = []
            def read_pair(self):
                return pair(1)
            def apply(self, step):
                self.log.append(step)
        c = Controller(trusted=(1, 2))
        c.observe(pair(1), 1)
        with self.assertRaises(RuntimeError):
            cycle(c, Broken(), clock=iter([3, 3.1, 3.2, 3.3, 3.4, 3.5]).__next__)
        self.assertEqual(Broken.log, [Step("open", 1), Step("isolate")])

    def test_scope(self):
        for n in (1, 2):
            self.assertTrue(rollback(n)[0].startswith("/ip firewall nat enable"))
            for step in (Step("open", 1), Step("open", 2), Step("quiet"), Step("isolate"), Step("start", 1)):
                for line in commands(step, n) + rollback(n):
                    self.assertNotRegex(line, r"ether[1-4]|poe-out|wireless")
            self.assertFalse(commands(Step("open", 3-n), n))
        self.assertFalse(commands(Step("start", 1), 2))

    def test_isolation_failure_latches(self):
        class Stuck:
            def apply(self, step):
                pass
            def read_pair(self):
                p = pair(1, 1)
                p[1]["bridge5"] = 1
                return p
        c = Controller(trusted=(1, 2))
        with self.assertRaisesRegex(RuntimeError, "Изоляция"):
            cycle(c, Stuck())
        c.reset()
        with self.assertRaisesRegex(RuntimeError, "сбоя"):
            cycle(c, Stuck())

    def test_failed_read(self):
        class Lost:
            def read_pair(self):
                raise RuntimeError("offline")
            def apply(self, step):
                self.last = step
        driver, c = Lost(), Controller()
        with self.assertRaises(RuntimeError):
            cycle(c, driver)
        self.assertEqual(driver.last, Step("isolate"))
        self.assertTrue(c.blocked)

    def test_explicit_trust_and_server(self):
        self.assertEqual(Controller().observe(pair(1), 1), Step("isolate"))
        p = pair()
        p[1].update(dhcp=1, gateway=1, dns=1)
        self.assertEqual(Controller().observe(p, 1), Step("isolate"))

    def test_timer_starts_after_quiet(self):
        c = Controller()
        p = pair()
        p[1]["dns"] = 1
        for t in range(11):
            self.assertEqual(c.observe(p, t), Step("quiet"))
        for t in range(11, 21):
            self.assertEqual(c.observe(pair(), t), Step("wait"))
        self.assertEqual(c.observe(pair(), 21), Step("start", 1))

    def test_baseline(self):
        from edge_auto import check_baseline
        for n in (1, 2):
            s = pair()[n]
            s.update(dhcp=int(n == 1), primary=int(n == 1), gateway=int(n == 1),
                     watch=int(n == 2), dns=1, nat=1, masq5=1, wan_client=1, client5=1)
            check_baseline(n, s)
            for key in ("nat", "masq5", "client5", "wan_client", "gateway", "watch", "mesh5", "dhcp"):
                with self.assertRaises(ValueError):
                    check_baseline(n, s | {key: 1 - s[key]})
