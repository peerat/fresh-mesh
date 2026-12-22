import unittest
from path_review import metrics,window


class PathReview(unittest.TestCase):
    def setUp(self):
        self.row = dict(interval=.05,tx=[[i*.05]*3 for i in range(600)],
                        rx=[[2.0]*600 for _ in range(3)],cpu=[])

    def test_common_deadline(self):
        s = metrics([None,1001,1000,51,50,1])
        self.assertEqual((s['missed'],s['late'],s['longest']),(2,2,2))
        self.assertEqual(s['maximum'],1000)
        self.assertIsNone(metrics([None])['p95'])

    def test_only_radio(self):
        self.row['rx'][2][:3] = [None,100,80]
        self.row['rx'][1][1] = 55
        self.assertEqual(window(self.row,'A')['radio_only_over_50_or_missing'],2)

    def test_window(self):
        with self.assertRaises(ValueError):
            window(self.row,'B')
        with self.assertRaises(ValueError):
            window(self.row,'C')
        self.row['cpu'] = [[32,4,1]]
        self.assertEqual(window(self.row,'B')['cpu01_median'],32)
        self.row['tx'][1][0] = 0
        with self.assertRaises(ValueError):
            window(self.row,'B')

    def test_invalid(self):
        for value in (True, -1, float('nan')):
            with self.assertRaises(ValueError):
                metrics([value])

    def test_single_poll_target(self):
        self.row['tx'] = self.row['tx'][:400]
        self.row['rx'] = [r[:400] for r in self.row['rx']]
        self.row['cpu'] = [[3,10],[3,20]]
        w = window(self.row,'P')
        self.assertEqual(w['poll_node'],3)
        self.assertEqual(w['poll_cpu_median'],15)
        self.assertIsNone(w['cpu01_median'])
        self.row['cpu'].append([1,40])
        with self.assertRaises(ValueError):
            window(self.row,'P')
