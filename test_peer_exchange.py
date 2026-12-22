import base64
import unittest
import peer_exchange as ex
import peer_signals as s

RADIOS = {i:f'02:00:00:00:00:0{i}' for i in s.IDS}


class Exchange(unittest.TestCase):
    def test_launch(self):
        cmd = ex.launch({1,2,3},2)
        self.assertEqual(cmd.count('/ping '),2)
        self.assertEqual(cmd.count('src-address=10.77.33.12 interface=field-l2 count=24'),2)
        self.assertNotIn('scheduler',cmd)

    def test_reject(self):
        for node in (True,'1',90):
            with self.assertRaises(ValueError):
                ex.launch({1,2},node)
        with self.assertRaises(ValueError):
            ex.sample('*1; :put 3',1)

    def test_counters(self):
        row = 'IC|10.77.33.11|10.77.33.12|24|23\n'
        self.assertEqual(ex.parse(row+'END',{1,2,3},1),{2:[24,23],3:None})
        for bad in (row,row+row+'END','BUSY\nEND',None):
            with self.assertRaises(ValueError):
                ex.parse(bad,{1,2},1)

    def test_roster(self):
        for radios in ({1:'bad'},RADIOS|{2:RADIOS[1]},RADIOS|{1:'x; /quit'}):
            with self.assertRaises(ValueError):
                s.publish(1,radios)

    def test_isolation(self):
        for n in s.IDS:
            draft=' '.join(s.prepare(n))
            self.assertIn('disabled=yes',draft)
            for side in ('in','out'):
                self.assertIn(f'chain=forward {side}-interface={s.IFACE} action=drop',draft)
            self.assertIn('dst-address-list='+s.TAG,draft)
            self.assertNotIn('fresh-ctl',draft)
            self.assertTrue(all(s.TAG in line for line in s.rollback()))

    def test_bindings(self):
        keys={n:base64.b64encode(bytes([n])*32).decode() for n in s.IDS}
        lines=s.peers(1,keys)
        self.assertEqual(len(lines),2)
        self.assertIn('allowed-address=198.19.43.20/32,198.19.43.21/32,198.19.43.23/32 ',lines[0])
        for bad in (keys|{2:keys[1]},keys|{3:'; /quit'},keys|{3:'AAAA'}):
            with self.assertRaises(ValueError):
                s.peers(1,bad)

    def test_result_is_temporary_and_separate(self):
        for n in s.IDS:
            body=s.poll(n,RADIOS)
            self.assertNotIn(':global',body)
            self.assertIn(f'list={s.TAG}-result address={s.addr(n)} timeout=9s comment=$fmObserved',body)
            self.assertFalse(any(s.TAG+'-result' in cmd for cmd in s.prepare(n)))
            self.assertTrue(any(s.TAG+'-result' in cmd for cmd in s.rollback()))

    def test_observation_only(self):
        for n in s.IDS:
            send,read=s.jobs(n,RADIOS)
            self.assertEqual(send.count('timeout=6s'),2)
            self.assertEqual(read.count('/ping '),4)
            self.assertIn('incomplete',read)
            self.assertIn('disabled=yes',send)
            self.assertIn('disabled=yes',read)
            for a,b in ((1,2),(1,3),(2,3)):
                self.assertIn(f'$fmSeen{a}{b} && $fmSeen{b}{a}',read)
            for token in ('/interface wireless set','/ip dhcp','/interface mesh','ether5'):
                self.assertNotIn(token,send+read)
