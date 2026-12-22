import itertools
import unittest
import clock_election as c
import clock_status as status


class Election(unittest.TestCase):
    def test_every_subset(self):
        for flags in itertools.product([False,True],repeat=3):
            active={n for n,ready in zip(c.IDS,flags) if ready}
            for root in (None,*c.IDS):
                expect=root if root in active else min(active,default=None)
                self.assertEqual(c.choose(active,root),expect)
        with self.assertRaises(ValueError):
            c.choose({True,3},1)

    def test_boot_closed(self):
        for n in c.IDS:
            rules=c.rules(n)
            self.assertEqual(len(rules),7)
            self.assertIn('dst-port=123 action=drop',rules[0])
            for rule in rules[1:]:
                self.assertIn('in-interface=fm-observe',rule)
                self.assertIn('address-list=FM-clock-v2-',rule)
                self.assertIn('dst-address='+c.addr(n)+' ',rule)
            self.assertIn('timeout=1d',c.seed(n))
            self.assertIn('start-time=startup',c.schedule(n))
            script=c.worker(n)
            for text in ('/interface wireless set','/ip dhcp','/system clock set','/interface mesh port'):
                self.assertNotIn(text,script)
            self.assertIn('($fmLevel = 9)',script)
            self.assertIn('($fmSource = $fmAddr)',script)
            self.assertIn(c.PROOF,script)

    def node(self,n,root):
        lead=n==root
        flags=['1','1','7',str(lead).lower()]
        for marker in (n,root if lead else None,None if lead else root,root):
            flags.extend(str(int(i==marker)) for i in c.IDS)
        return dict(election=status.parse('|'.join(flags),n),startup=2,
                    state='using-local-clock' if lead else 'synchronized',
                    stratum=8 if lead else 9,source_node=None if lead else root)

    def test_every_leader(self):
        for root in c.IDS:
            nodes={n:self.node(n,root) for n in c.IDS}
            self.assertEqual(status.review(nodes)['leader'],root)
            self.assertTrue(all(v['ok'] for v in nodes.values()))

    def test_split_stale_and_missing(self):
        nodes={n:self.node(n,n) for n in c.IDS}
        self.assertIsNone(status.review(nodes)['leader'])
        self.assertFalse(any(v['ok'] for v in nodes.values()))
        nodes={n:self.node(n,3) for n in c.IDS}
        nodes[1]['election']['vote']=2
        nodes[2]={'state':'unreachable'}
        status.review(nodes)
        self.assertFalse(nodes[1]['ok'] or nodes[2]['ok'])
        nodes[3]['election']['ready']=False
        status.review(nodes)
        self.assertFalse(nodes[3]['ok'])

    def test_all_cold_even_with_stale_ntp_state(self):
        nodes={n:self.node(n,1) for n in c.IDS}
        for n,row in nodes.items():
            row['election']=status.parse('|'.join(['1','1','7','false']+['0']*12),n)
        self.assertEqual(status.review(nodes),dict(leader=None,serving=[]))
        self.assertFalse(any(row['ok'] for row in nodes.values()))

    def test_unexpected_follower(self):
        for change in (dict(source_node=3),dict(stratum=10),dict(startup=1)):
            nodes={n:self.node(n,1) for n in c.IDS}
            nodes[2].update(change)
            status.review(nodes)
            self.assertFalse(nodes[2]['ok'])

    def test_rollback_order(self):
        for n in c.IDS:
            commands=c.rollback(n)
            self.assertIn('scheduler remove',commands[0])
            self.assertIn('filter remove',commands[-1])
            self.assertIn(c.TAG,commands[-1])
            self.assertNotIn('FM-time-v1',' '.join(commands))
            for key in (c.SERVE,c.PEER,c.VOTE,c.PROOF,c.READY):
                self.assertIn(c.clear(key),commands[1:-1])

    def test_restart_only_on_promotion_or_server_repair(self):
        for n in c.IDS:
            code=c.worker(n)
            self.assertEqual(code.count('/system ntp client set enabled=no'),1)
            self.assertTrue(code.startswith(':if (![/system ntp client get enabled])'))
            start=code.index(':if ((!$fmServer)')
            end=code.index('/system ntp server set enabled=yes',start)
            self.assertIn('/system ntp client set enabled=no; :delay 1200ms; /system ntp client set enabled=yes',code[start:end])
