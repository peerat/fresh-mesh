import unittest
import edge_live as live


class Live(unittest.TestCase):
    def test_persistent_gate(self):
        for node in (1, 2):
            script = live.tick(node)
            self.assertNotIn('/interface mesh port add', script)
            self.assertNotIn('/interface mesh port remove', script)
            self.assertIn('/interface mesh port disable', script)
            self.assertIn('/interface mesh port enable', script)
            self.assertIn('$fmLastLink != $fmLink', script)
            self.assertIn('$fmAck != 1', script)
            self.assertIn('> 3s', script)
            self.assertIn('on-error=', script)
            self.assertNotIn('allow-remote-requests=yes', script)
            self.assertNotIn('/ip address enable', script)
            self.assertNotIn('/ip firewall nat enable', script)
            self.assertEqual('/ip dhcp-server enable' in script, node == 1)
            self.assertNotRegex(script, r'ether[1-4]|poe-out')
            self.assertIn('> 5s', live.watchdog(node))
            self.assertIn(' :set fmLiveReset true', live.watchdog(node))

    def test_install_order(self):
        for node in (1, 2):
            scripts = live.scripts(node)
            self.assertEqual(sum('disabled=yes interval=1s' in s for s in scripts), 2)
            self.assertTrue(all('policy=read,write,test' in s for s in scripts))
            lines = live.activate(node)
            self.assertIn('/interface mesh port add', lines[-3])
            self.assertIn('disabled=yes', lines[-3])
            self.assertIn(live.GUARD, lines[-2])
            self.assertIn(live.TICK, lines[-1])
            self.assertTrue(any('/ip firewall nat disable' in s for s in lines[:-3]))
            self.assertTrue(any('/ip dhcp-client disable' in s for s in lines[:-3]))
            self.assertFalse(any('poe-out' in s for s in lines))
            self.assertIn('slave', live.revert(node)[1])
            self.assertIn(live.TICK, live.retire(node)[0])
        self.assertTrue(any('fresh-watch02' in s for s in live.activate(2)))
        with self.assertRaises(ValueError):
            live.activate(3)

    def test_health(self):
        from edge_lab import CHECKS, MORE
        def node():
            return dict.fromkeys([*CHECKS, *MORE, *live.EXTRA], 0) | dict(
                lan3=1, lan4=1, ap=1, mesh5=1, port=1, tasks=2, peer=1, alive=1)
        pair = {1: node(), 2: node()}
        self.assertEqual(live.health(pair)['mode'], 'isolated')
        pair[1].update(dhcp=1, primary=1)
        self.assertEqual(live.health(pair)['mode'], 'local')
        pair[2].update(wan_link=1, open=1)
        self.assertEqual(live.health(pair)['mode'], 'check')
        pair[1].update(dhcp=0, primary=0)
        self.assertEqual(live.health(pair)['mode'], 'external')
        pair[1]['wan_link'] = 1
        self.assertEqual(live.health(pair)['mode'], 'check')
        pair[2]['open'] = 0
        self.assertEqual(live.health(pair)['mode'], 'dual')
        pair[2]['alive'] = 0
        self.assertEqual(live.health(pair)['mode'], 'check')
        with self.assertRaises(ValueError):
            live.decode(['0']*3)


class Compact(unittest.TestCase):
    def test_candidate(self):
        import edge_router as r
        original = live.tick(1)
        compact = live.tick(1, compact=True)
        self.assertLess(len(compact), len(original))
        self.assertIn(original, live.scripts(1)[2])
        for signal in ('empty','link'):
            self.assertEqual(compact.count(r.counter(signal)), 1)
        for marker in (r.ISOLATED, r.SAFE, live.emergency(1), 'FM drift',
                       '>= 10s', '>= 2s', '> 3s', '< 4s', 'fmLiveBeat $fmNow'):
            self.assertIn(marker, compact)
        with self.assertRaises(ValueError):
            live.tick(2, compact=True)

    def test_simulated_only(self):
        import edge_compare
        for version in (False, True):
            code = edge_compare.instrument(version)
            for symbol in 'COSDG':
                self.assertIn(f'($trace."{symbol}")', code)
        self.assertNotRegex(edge_compare.query(), r'/|:global|:parse|:execute|\[')
