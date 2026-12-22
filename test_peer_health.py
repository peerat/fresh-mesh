import unittest
import peer_health as h

STAR='0;100;100;100;0;1000000;100;1000000;0'


def frame(t):
    return {n:h.parse(n,f'01:00:{t:02}\n{t}\n{t}\n2\n01:00:{t:02}|1|{int(n!=1)}|{STAR}\nEND')
            for n in h.IDS}


class Health(unittest.TestCase):
    def test_good(self):
        self.assertTrue(h.compare(frame(1),frame(8))['consistent'])
        self.assertEqual(h.seconds('1w2d03:04:05'),9*86400+3*3600+245)

    def test_partial(self):
        for missing in ('unreachable','missing','incomplete'):
            self.assertFalse(h.compare(frame(1),frame(8)|{3:dict(state=missing)})['consistent'])

    def test_stopped(self):
        for update in (dict(send=1),dict(poll=1),dict(age=7),dict(jobs=1)):
            rows=frame(8)
            rows[2].update(update)
            self.assertFalse(h.compare(frame(1),rows)['consistent'])

    def test_bad_record(self):
        for text in ('1|2|'+STAR,'2|0|'+STAR,'1|0|'+STAR.replace('100;', '1000000;',1)):
            with self.assertRaises(ValueError):
                h.parse(1,'01:00:01\n2\n3\n2\n01:00:00|'+text+'\nEND')

    def test_timeout(self):
        prefix='01:00:10\n2\n3\n2\n'
        self.assertEqual(h.parse(1,prefix+'END')['state'],'missing')
        self.assertEqual(h.parse(1,prefix+'incomplete\nEND')['state'],'incomplete')
        self.assertEqual(h.parse(1,prefix+'01:00:00|1|0|'+STAR+'\nEND')['state'],'stale')
