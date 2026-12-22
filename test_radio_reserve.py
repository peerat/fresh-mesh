import itertools
import unittest
from dataclasses import replace
import radio_reserve as r


def tick(s):
    op = r.action(s)
    if not op:
        return s
    key, value = op.split('_')
    return replace(s, **{key: value == 'on'})


class Reserve(unittest.TestCase):
    def test_arbitrary_flaps(self):
        for a, b in itertools.product((False, True), repeat=2):
            for events in itertools.product((False, True), repeat=8):
                s = r.Radio(a, b, False)
                for up in events:
                    s = tick(replace(s, heard=up))
                    self.assertFalse(s.primary and s.backup)
                for _ in range(3):
                    s = tick(s)
                self.assertEqual((s.primary, s.backup), (s.heard, not s.heard))

    def test_scope(self):
        body = r.body()
        self.assertEqual(body.count('{'), body.count('}'))
        self.assertNotRegex(body, 'dhcp|ether[1-5]|:delay|password')
        self.assertIn('static-mesh', body)
        self.assertIn('fresh-wds01 running', body)
        self.assertEqual(len(r.install()), 2)

    def test_diagnostics(self):
        from test_star_check import samples
        import star_check
        data = samples()
        for n, lines in data.items():
            lines[-len(star_check.checks(n)):] = [v for _, v in r.checks(n).values()]
        self.assertEqual(r.report(data)['mode'], 'radio-reserve-ready')
        for i in (-1, -2, -3, -4):
            data[3][i] = '0'
            self.assertTrue(r.report(data)['issues'])
            data[3][i] = '1'
