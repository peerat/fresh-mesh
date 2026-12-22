import unittest
from test_radio_policy import sample
from tx_windows import assess,compare,request,packets,PATHS


def series(label, start):
    rows = []
    for i in range(3):
        row = sample(start+i*61)
        row.update(phase=label,ping={p:dict(sent=1000,received=1000,longest=0,p95_ms=10) for p in PATHS})
        rows.append(row)
    return rows


def batch(misses=()):
    received = 200-len(misses)
    lines = [f'{i} 198.18.0.2 '+('timeout' if i in misses else '1400 64 2ms') for i in range(200)]
    return '\n'.join(lines+[f'sent=200 received={received} packet-loss=0%',str(received)])


class Windows(unittest.TestCase):
    def setUp(self):
        self.rows = series('A',1)
        self.b = series('B',200)
        self.c = series('C',400)

    def test_request(self):
        host,cmd = request(2)
        self.assertEqual(host,1)
        self.assertIn('interval=50ms count=200',cmd)
        with self.assertRaises(ValueError):
            request(1)

    def test_isolated_then_burst(self):
        stat = self.rows[0]['ping']['1-2']
        stat.update(received=999,longest=1)
        self.assertEqual(assess(self.rows)['action'],'trial_lower')
        stat.update(received=998)
        self.assertEqual(assess(self.rows)['reason'],'loss')
        stat.update(longest=2)
        self.assertEqual(assess(self.rows)['reason'],'burst')

    def test_bad_data(self):
        self.assertEqual(assess(self.rows[:2])['action'],'hold')
        self.rows[1]['radio']['links']['3-1']['missing']=1
        self.assertEqual(assess(self.rows)['action'],'hold')
        self.assertEqual(compare(self.rows,self.b,self.c),'inconclusive')

    def test_regression(self):
        self.assertEqual(compare(self.rows,self.b,self.c),'no_regression_observed')
        for w in self.b:
            w['ping']['1-3']['p95_ms']=12
        self.assertEqual(compare(self.rows,self.b,self.c),'possible_regression')

    def test_boundary(self):
        data=[batch(),batch([199]),batch([0]),batch(),batch()]
        self.assertEqual(packets(data,2)['longest'],2)
        with self.assertRaises(ValueError):
            packets(data,3)

    def test_repeated_and_gap(self):
        for row in self.rows[:2]:
            row['ping']['1-2'].update(received=998,longest=1)
        result = assess(self.rows)
        self.assertEqual(result['paths']['1-2']['pattern'],'repeated_excess')
        self.assertEqual(result['paths']['1-3']['pattern'],'clear')
        self.rows[-1]['start'] += 7
        self.assertEqual(assess(self.rows)['reason'],'window_gap')

    def test_short_control_is_separate(self):
        with self.assertRaises(ValueError):
            packets([batch()]*5, 2, batch_size=40)

    def test_incomplete_controls(self):
        self.assertEqual(compare(self.rows,[],self.c),'inconclusive')
        self.b[0]['radio']['max_gap'] = float('nan')
        self.assertEqual(compare(self.rows,self.b,self.c),'inconclusive')

    def test_higher_loss_during_step(self):
        self.b[2]['ping']['1-2'].update(received=999,longest=1)
        self.assertEqual(compare(self.rows,self.b,self.c),'possible_regression')
        self.c[0]['ping']['1-2'].update(received=999,longest=1)
        self.assertEqual(compare(self.rows,self.b,self.c),'no_regression_observed')
