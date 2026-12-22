import itertools
import unittest
import wds_recovery as w


class Recovery(unittest.TestCase):
    def test_route_binding(self):
        for failed in ('1 true true', '3 true false', '3 false true'):
            rx,bound,via = failed.split()
            self.assertFalse(w.decode(f'WDS 1 true false {rx} {bound} {via}').delivered)
        self.assertTrue(w.decode('WDS 2 false true 2 true true').delivered)
        for invalid in ('WDS 1 true true 3 false true','WDS 0 false true 3 true true',
                        'WDS 1 true true 1 true true','timeout'):
            with self.assertRaises(ValueError):
                w.decode(invalid)

    def test_known_good(self):
        m = w.State()
        good = w.Sample(True,False,True,True)
        bad = w.Sample(True,False,True,False)
        for _ in range(3):
            self.assertEqual(m.tick(good),'hold')
        self.assertTrue(m.verified)
        for x in (bad,bad,good,bad,bad):
            self.assertEqual(m.tick(x),'hold')
        self.assertEqual(m.tick(bad),'primary_off')
        self.assertEqual(m.tick(w.Sample(False,False,True,False)),'backup_on')

    def test_interlock(self):
        for values in itertools.product((False,True),repeat=4):
            s = w.Sample(*values)
            for age in (0,5,29,239):
                op=w.State(s.leg,age,0,2,4,True).tick(s)
                if s.main and s.alt:
                    self.assertEqual(op,'backup_off')
                if op.endswith('_on'):
                    self.assertEqual(s.leg,0)
                if op=='primary_on':
                    self.assertTrue(s.heard)

    def test_cooldown(self):
        m = w.State()
        for delay in (60,120,240,240):
            for _ in range(6):
                op = m.tick(w.Sample(True,False,True,False))
            self.assertEqual(op,'primary_off')
            self.assertEqual(m.cooldown,delay)
            for _ in range(delay-1):
                self.assertEqual(m.tick(w.Sample(False,True,True,True)),'hold')
            self.assertEqual(m.tick(w.Sample(False,True,True,True)),'backup_off')
        for _ in range(30):
            m.tick(w.Sample(True,False,True,True))
        self.assertEqual(m.cooldown,30)

    def test_scenarios(self):
        for scenario in ('flap','outage','stuck'):
            trace = w.simulate(scenario)
            self.assertIn([2, True, 'hold'],[x['status'] for x in trace])
            self.assertEqual(trace[-1]['status'],[1,True,'hold'])
        self.assertFalse(any(x['status'][1] for x in w.simulate('both_down') if x['tick']>=5))

    def test_read_only(self):
        macs = ('02:00:00:00:00:01','02:00:00:00:00:02')
        for cmd in (w.query(macs),w.preview(w.State(), w.Sample(True,False,True,False))):
            self.assertNotRegex(cmd,r' (enable|disable|add|remove|set) |:global')
        self.assertIn('fresh-radio03 and disabled=yes',w.candidate(macs))
        with self.assertRaises(ValueError):
            w.query([macs[0],macs[0]])
