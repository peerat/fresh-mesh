import unittest
from radio_policy import evaluate, tx_feedback, propose

GRAPH = {1: [2, 3], 2: [1], 3: [1]}
KEYS = ('1-2', '2-1', '1-3', '3-1')


def sample(t, f=2462, loss=0, delay=20):
    links = {key: dict(missing=0, uptime_drops=0,
                       **{'signal-strength': dict(count=20, low=-43, median=-34, high=-28),
                          'signal-to-noise': dict(count=20, low=35, median=50, high=60)})
             for key in KEYS}
    return dict(start=t, end=t+60, mhz=f, disconnects=[],
                radio=dict(count=20, max_gap=4, start_gap=1, end_gap=2,
                           nodes={i: dict(errors=0) for i in GRAPH}, links=links),
                ping={k:dict(sent=1500, received=1500-loss, p95_ms=delay) for k in KEYS})


class PolicyTest(unittest.TestCase):
    def setUp(self):
        self.rows = [sample(1, loss=18), sample(70,2412), sample(140,2412), sample(210,loss=25)]
        self.ready = dict(members=set(GRAPH), ready=dict.fromkeys(GRAPH, 7), wired=set(GRAPH),
                          generation=7, cooldown_seconds=900, client_clear=True, rollback_ready=True)

    def select(self):
        return evaluate(self.rows,2462,[2462,2412])

    def test_change(self):
        result = self.select()
        self.assertEqual(result['candidate'],2412)
        self.assertEqual(propose(result, {}, **self.ready)['action'],'trial_channel')

    def test_missing_repetition(self):
        self.rows.pop()
        self.assertEqual(self.select()['reason'],'repeat')

    def test_return_on_lost_registration(self):
        self.rows[1]['radio']['links']['2-1']['uptime_drops']=1
        self.assertEqual(self.select()['action'],'hold')

    def test_bad_reverse_path(self):
        self.rows[1]['ping']['2-1']['received']=1200
        self.assertEqual(self.select()['action'],'hold')

    def test_delay_regression(self):
        self.rows[2]['ping']['3-1']['p95_ms']=30
        self.assertEqual(self.select()['action'],'hold')

    def test_incomplete_samples(self):
        self.rows[0]['radio']['nodes'][1]['errors']=1
        with self.assertRaises(ValueError):
            self.select()

    def test_guard(self):
        for field, value in [('wired',{1,2}), ('ready',{1:7,2:6,3:7}), ('generation',8),
                             ('client_clear',False), ('rollback_ready',False), ('cooldown_seconds',899)]:
            inputs = dict(self.ready)
            inputs[field]=value
            self.assertEqual(propose(self.select(),{},**inputs)['action'],'hold')

    def test_power_uses_receiver_and_weakest_neighbor(self):
        rows = [sample(1),sample(80)]
        for s in rows:
            s['radio']['links']['3-1']['signal-strength'].update(low=-80,median=-75)
        advice = tx_feedback(rows,GRAPH)
        self.assertEqual(advice[1]['action'],'check_path')
        self.assertEqual(advice[3]['delta_db'],-2)
        self.assertEqual(tx_feedback(rows,GRAPH,{1})[1]['action'],'restore_default')
        del rows[1]['radio']['links']['3-1']
        self.assertFalse(tx_feedback(rows,GRAPH))

    def test_one_variable_per_trial(self):
        rows = [sample(1),sample(80)]
        advice = tx_feedback(rows,GRAPH)
        decision = propose(evaluate(rows,2462,[2462]),advice,**self.ready)
        self.assertEqual(decision['node'],1)
        self.assertNotIn('mhz',decision)
        self.assertNotIn('node',propose(self.select(),advice,**self.ready))

    def test_feedback_blocks_missing_telemetry(self):
        rows = [sample(1),sample(80)]
        rows[1]['radio']['links']['2-1']['signal-strength']['count']=19
        self.assertEqual(tx_feedback(rows,GRAPH),{})

    def test_split_graph(self):
        for row in self.rows:
            row['radio']['links']['4-5'] = row['radio']['links']['1-2']
            row['radio']['links']['5-4'] = row['radio']['links']['1-2']
        with self.assertRaisesRegex(ValueError, 'разделена'):
            self.select()

    def test_duplicate_power_windows(self):
        row = sample(1)
        self.assertFalse(tx_feedback([row,row], GRAPH))

    def test_missing_all_reverse_samples(self):
        for row in self.rows:
            del row['ping']['3-1']
        with self.assertRaises(ValueError):
            self.select()

    def test_abort_blocks_trial(self):
        with_stop = dict(self.select(), reason='campaign_stopped')
        self.assertEqual(propose(with_stop, {}, **self.ready)['action'], 'hold')

    def test_partial_membership_cannot_elect_channel(self):
        ready = dict(self.ready, members={1,2}, wired={1,2}, ready={1:7,2:7})
        self.assertEqual(propose(self.select(), {}, **ready)['action'], 'hold')

    def test_short_window_only_for_screening(self):
        for row in self.rows:
            for stats in row['ping'].values():
                stats['received'] -= 1000
                stats['sent'] -= 1000
        self.assertEqual(self.select()['reason'], 'validate_candidate')
