import itertools
import unittest
from dataclasses import replace
from pair_transport import State
from triangle import commands, controller, step


class Triangle(unittest.TestCase):
    def test_paths(self):
        for bits in itertools.product((False, True), repeat=7):
            state, third = State(*bits[:6]), bits[6]
            for _ in range(12):
                cmd = step(state, third)
                if cmd in ('1 on', '2 on'):
                    self.assertFalse(third or state.radio or state.joined)
                    self.assertTrue(state.off1 and state.off2)
                if cmd == 'third on':
                    self.assertTrue(state.radio and state.off1 and state.off2)
                    self.assertFalse(state.link1 or state.link2)
                if cmd:
                    key, val = cmd.split()
                    if key == 'third':
                        third = val == 'on'
                    elif key == 'radio':
                        state = replace(state, radio=val == 'on')
                    else:
                        state = replace(state, **{'off'+key: val == 'off'})
                state = replace(state, joined=state.radio)
            self.assertIsNone(step(state, third))
            self.assertEqual(third, not (state.link1 or state.link2))
            self.assertEqual(third, state.radio)
            self.assertEqual(int(third)+int(not state.off1)+int(not state.off2), 1)

    def test_scope(self):
        body = controller()
        self.assertEqual(body.count('{'), body.count('}'))
        self.assertLess(body.index('disable $fmThird'), body.index('enable $fmOne'))
        for n in (1, 2, 3):
            edits = commands(n, '02:01:02:03:04:05')
            self.assertNotRegex(' '.join(edits), r'ether[345]|dhcp|password|poe-out')
        for p in ('aa','FF:FF:FF:FF:FF:FF','02:01:02:03:04:05;'):
            with self.assertRaises(ValueError):
                commands(3,p)

    def test_status(self):
        from test_star_check import samples
        from triangle import checks, report
        import star_check
        data = samples()
        for n, lines in data.items():
            lines[24] = '2'
            lines[23] = '2' if n == 2 else '0'
            lines[-len(star_check.checks(n)):] = [v for _, v in checks(n).values()]
        self.assertEqual(report(data)['mode'], 'radio-triangle-local')
        for n, i in ((1, -1), (2, 23), (3, -1), (3, 0), (3, 24)):
            before = data[n][i]
            data[n][i] = '9'
            self.assertTrue(report(data)['issues'])
            data[n][i] = before
