import unittest
from itertools import product
import edge_wire as w
import edge_wire_health as h


def frames(bits='000'):
    count=bits.count('1')
    target=1 if not count else bits.index('1')+1 if count==1 else 0
    def packet(n,t):
        local=str(bits[n-1]=='1').lower()
        return h.parse(f'00:12:{t:02}\n{local}\n{t}\n{t}\n2\n8\n00:12:{t-1:02}|{bits}|{target}\nEND')
    return [{n:packet(n,t) for n in w.IDS} for t in (10,17)]


class Wire(unittest.TestCase):
    def test_distinct_channels(self):
        all_ips=set()
        for n in w.IDS:
            self.assertEqual(len(set(w.aliases(n))),2)
            all_ips.update(w.aliases(n))
            self.assertNotIn(w.addr(n),w.aliases(n))
            rules=w.rules(n)
            self.assertEqual(len(set(rules)),8)
            for cmd in rules:
                for field in ('in-interface=fm-observe','chain=input','protocol=icmp','src-address=','dst-address='):
                    self.assertIn(field,cmd)
                self.assertIn('src-address-list='+w.TAG if 'icmp-options=8:0' in cmd else 'connection-state=established',cmd)
            for p in w.IDS:
                if p==n:
                    continue
                for src in w.aliases(n):
                    self.assertIn(f'address={w.addr(p)} src-address={src}',w.poll(n))
                    self.assertIn('address='+src+' timeout=6s',w.publish(p))
                    self.assertTrue(any(f'src-address={src} dst-address={w.addr(p)} ' in line for line in w.rules(p)))
        self.assertEqual(len(all_ips),6)

    def test_no_actuator(self):
        for n in w.IDS:
            self.assertEqual(len(w.jobs(n)),2)
            for line in w.jobs(n)+w.rollback()+w.rules(n):
                self.assertNotRegex(line,r'/ip dhcp|/interface (mesh|wireguard|wireless)|/system ntp|/interface ethernet (set|enable|disable)')
                self.assertIn(w.TAG,line)
            self.assertIn('timeout=9s',w.poll(n))
            self.assertIn('fmCarrier = [/interface ethernet get ether5 running]',w.poll(n))
            self.assertEqual(w.poll(n).count(':set fmValid false'),2)

    def test_every_vector(self):
        for case in product('01',repeat=3):
            bits=''.join(case)
            result=h.compare(*frames(bits))
            self.assertTrue(result['consistent'])
            self.assertFalse(result['applied'])
            self.assertEqual(result['mode'],['local','external','conflict','conflict'][bits.count('1')])

    def test_loss_stale_reboot_or_wrong_vote(self):
        for change in (dict(state='incomplete'),dict(state='stale'),dict(uptime=2),
                       dict(local=True),dict(bits='010'),dict(target=2),dict(send=10),
                       dict(read=10),dict(age=9)):
            a,b=frames()
            b[3].update(change)
            self.assertEqual(h.compare(a,b)['mode'],'hold')
        self.assertFalse(h.compare(frames()[0],frames('100')[1])['consistent'])

    def test_malformed(self):
        for sample in ('00:00:20\nfalse\n3\n2\n2\n8\n00:00:19|00x|1\nEND',
                       '00:00:20\nfalse\n3\n2\n2\n7\nincomplete\nEND'):
            with self.assertRaises(ValueError):
                h.parse(sample)
        self.assertEqual(h.parse('00:00:20\nfalse\n3\n2\n2\n8\n00:00:09|000|1\nEND')['state'],'stale')
