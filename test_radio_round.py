import unittest
from dataclasses import replace

from radio_round import Plan, Member, simulate


class Round(unittest.TestCase):
    def setUp(self):
        self.rows = tuple((i, str(i)*64, 'a'*64) for i in range(1, 4))
        self.plan = Plan(1, self.rows, 2412)
        self.member = Member(self.rows[0], {}, self.rows)
        self.ok = dict(wired=True, guarded=True, clear=True)

    def test_binding(self):
        for change in (dict(target=2462), dict(ttl=30), dict(generation=True),
                       dict(members=self.rows[::-1]), dict(members=self.rows*2)):
            with self.assertRaises(ValueError):
                replace(self.plan, **change)
        self.assertFalse(self.member.arm(replace(self.plan, members=self.rows[:2]), 0, **self.ok))
        for key in self.ok:
            self.assertFalse(self.member.arm(self.plan, 0, **{**self.ok, key:False}))

    def test_active_must_be_confirmed(self):
        m = self.member
        self.assertTrue(m.arm(self.plan, 0, **self.ok))
        votes = {i:(self.plan.digest, 'vote') for i in (2,3)}
        m.tick(1, {**votes, 3:(replace(self.plan, generation=2).digest,'vote')})
        self.assertEqual(m.phase, 'ready')
        m.tick(2, votes)
        m.tick(3, votes)
        self.assertEqual(m.frequency, 2412)
        m.tick(25, votes, writable=False)
        self.assertEqual(m.phase, 'recover')
        restarted = Member(m.identity, m.journal, self.rows, frequency=m.frequency)
        self.assertFalse(restarted.arm(replace(self.plan, generation=2), 0, **self.ok))
        restarted.tick(0, {})
        self.assertEqual(restarted.frequency, 2462)
        self.assertFalse(restarted.arm(self.plan, 1, **self.ok))

    def test_channel_policy(self):
        from radio_round import channel_plan
        from radio_policy import evaluate
        from test_radio_policy import sample
        data = [sample(1, loss=18), sample(70,2412), sample(140,2412), sample(210,loss=25)]
        decision = evaluate(data, 2462, [2462,2412])
        args = dict(generation=1, ready={1:1,2:1,3:1}, wired={1,2,3},
                    cooldown_seconds=900, client_clear=True, rollback_ready=True)
        self.assertEqual(channel_plan(decision, self.rows, **args), self.plan)
        args['wired'] = {1,2}
        self.assertIsNone(channel_plan(decision, self.rows, **args))

    def test_bad_response(self):
        self.member.arm(self.plan, 0, **self.ok)
        self.member.tick(1, {2:None, 3:(self.plan.digest, 'vote')})
        self.assertEqual(self.member.phase, 'ready')

    def test_clock(self):
        self.member.arm(self.plan, 50, **self.ok)
        self.member.tick(49, {})
        self.assertEqual(self.member.phase, 'home')

    def test_scale(self):
        for n in (2, 3, 5, 10, 20, 50, 89):
            for fault in ('none', 'partition', 'late', 'loss', 'reboot'):
                result = simulate(n, fault)
                self.assertTrue(result['all_home'])
                peak = max(row['counts']['active'] for row in result['trace'])
                self.assertEqual(peak, {'loss':n-1,'late':0}.get(fault,n))
