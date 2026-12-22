import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tx_compare import phase, review
from tx_profile import RATES


def sample(start):
    def snapshot(t):
        return [None, None, [0,0,[{'uptime':f'{t}s','signal-strength':'-30dBm'}]]]
    return dict(interval=.05, tx=[[i*.05]*3 for i in range(600)],cpu=[],
                rx=[[2.0]*600 for _ in range(3)],begin=snapshot(start),end=snapshot(start+32))


class Trial(unittest.TestCase):
    def test_registration(self):
        self.assertTrue(phase([sample(5),sample(38)])['stable'])
        self.assertFalse(phase([sample(5),sample(1)])['stable'])

    def test_power(self):
        with TemporaryDirectory() as folder:
            d = Path(folder)
            for label in 'ABC':
                for i in range(2):
                    (d/f'{label}{i}.json').write_text(json.dumps(sample(5+32*i)))
            before = dict.fromkeys(RATES,20)
            after = dict.fromkeys(RATES,18)
            p = d/'powers.json'
            p.write_text(json.dumps([before,after]))
            self.assertEqual(review(d)['phases']['A']['delivery']['03']['sent'],1200)
            after['HT20-7']=20
            p.write_text(json.dumps([before,after]))
            with self.assertRaises(ValueError):
                review(d)

    def test_controls_and_fixed(self):
        with TemporaryDirectory() as folder:
            d = Path(folder)
            for label in 'AHLC':
                for i in range(2):
                    (d/f'{label}{i}.json').write_text(json.dumps(sample(10+32*i)))
            self.assertEqual(review(d)['profile'],'controls_only')
            for label,level in [('H',20), ('L',18)]:
                (d/f'{label}-rates.json').write_text(json.dumps(dict.fromkeys(RATES,level)))
            self.assertEqual(review(d)['profile'],'fixed_20_18')
            (d/'H-rates.json').write_text('{}')
            with self.assertRaises(ValueError):
                review(d)
