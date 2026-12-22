from itertools import product
import unittest

import edge_ack as ack
import edge_ack_health as health


def snapshot(root,links,active,t):
    result={}
    for n in ack.IDS:
        up = links[n-1]=='1'
        serving = active[n-1]=='1'
        state=[f'00:01:{t:02}',str(up).lower(),str(int(serving and not up)),
               str(int(serving and up)),str(t),'1','16',
               f'00:01:{t-2:02}|{root}|{links}|{active}','END']
        result[n]=health.parse('\n'.join(state))
    return result


class Confirmations(unittest.TestCase):
    def test_states(self):
        for root,links,mask in product(ack.IDS,ack.BITS,product('01',repeat=3)):
            active=''.join(mask)
            result=health.compare(*(snapshot(root,links,active,t) for t in (10,19)))
            target=ack.BITS.index(links) or root
            valid=active=='000' or active==ack.BITS[target]
            self.assertEqual(result['consistent'],valid)
            self.assertFalse(result['authorized'] or result['applied'])

    def test_expired_or_inconsistent(self):
        for update in (dict(center=2),dict(state='stale'),dict(dhcp=False),
                       dict(links='010'),dict(read=10),dict(uptime=1),dict(age=11),
                       dict(seen='000'),dict(opened=True),dict(link=True)):
            first,last=(snapshot(1,'000','100',t) for t in (10,19))
            last[1].update(update)
            self.assertEqual(health.compare(first,last)['phase'],'hold')
        self.assertFalse(health.compare({}, {})['consistent'])

    def test_isolation(self):
        for n in ack.IDS:
            self.assertEqual(len(ack.jobs(n)),1)
            self.assertEqual(ack.jobs(n)[0].count(ack.context(n)),1)
            self.assertIn(ack.signal(n),ack.jobs(n)[0])
            rules=ack.rules(n)
            self.assertEqual(len(set(rules)),16)
            for line in rules:
                self.assertIn('in-interface=fm-observe protocol=icmp',line)
                self.assertIn('chain=input',line)
                if 'icmp-options=8:0' in line:
                    self.assertIn('src-address-list='+ack.TAG,line)
                    self.assertIn('packet-size=',line)
                else:
                    self.assertIn('connection-state=established',line)
            for cmd in ack.jobs(n)+ack.rollback():
                self.assertNotRegex(cmd,r'/(?:ip dhcp-server|interface [a-z ]+|system ntp) (?:set|add|disable|enable|remove)')
            self.assertIn('fmInitial = $fmState',ack.poll(n))
            self.assertEqual(ack.poll(n).count('/ping '),4)
            self.assertIn('fmAge <= 9s',ack.context(n))

    def test_bad_inputs(self):
        for n in (True,4,0):
            with self.assertRaises(ValueError):
                ack.jobs(n)
        for value in ('00:01:10|1|101|000','00:01:10|1|000|1?0','00:01:10|0|000|000'):
            with self.assertRaises(ValueError):
                health.parse('00:01:11\nfalse\n1\n0\n5\n1\n16\n'+value+'\nEND')
