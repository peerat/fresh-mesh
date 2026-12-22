import re
import tempfile
import unittest
from pathlib import Path

from peer_paths import compare
from test_peer_check import sample


class Paths(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folders = []
        for order in [(1,2,3),(2,1,3),(3,2,1)]:
            def remap(match):
                rank = int(match[1])
                return f'0x{rank}000.02:FE:AC:CE:20:0{order[rank-1]}'

            def fixed(text):
                return re.sub(r'0x8000\.02:FE:AC:CE:20:0([123])',remap,text)

            folder = Path(temp.name) / str(order[0])
            self.folders.append(folder)
            bridges, ports = sample(order)
            for d in (folder,folder.with_name(folder.name+'-end')):
                d.mkdir()
                for i,v in bridges.items():
                    (d / f'bridge-{i}.txt').write_text(fixed(v))
                for (a,b),v in ports.items():
                    (d / f'{a}-{b}.txt').write_text(fixed(v) +
                        '\nport-id: 0x80.1\ndiscard-transitions: 0\nforward-transitions: 1\ntopology-changes: 2')
            for a,b in ports:
                (folder / f'{a}-{b}.ping').write_text(
                    f'0 198.18.0.{b} 1400 64 7ms\nsent=1 received=1 packet-loss=0%\n1')

    def test_paths(self):
        rows = compare(self.folders)
        self.assertEqual(len(rows),18)
        self.assertEqual([p for s,p,r in rows if p[0]==1 and p[-1]==2],[(1,2),(1,2),(1,3,2)])

    def test_require_roots(self):
        with self.assertRaises(ValueError):
            compare(self.folders[:2])

    def test_wrong_direction(self):
        p = self.folders[0] / '1-2.ping'
        p.write_text(p.read_text().replace('0.2 ', '0.3 '))
        with self.assertRaises(ValueError):
            compare(self.folders)


    def test_reject_change_between_samples(self):
        p = self.folders[1].with_name('2-end') / '1-3.txt'
        p.write_text(p.read_text().replace('topology-changes: 2', 'topology-changes: 4'))
        with self.assertRaisesRegex(ValueError, 'topology-changes'):
            compare(self.folders)

    def test_summary(self):
        from peer_paths import summarize
        totals = summarize(self.folders)
        self.assertEqual(totals[(1,2)], (4,4))
        self.assertEqual(totals[(2,1,3)], (2,2))
        with self.assertRaises(ValueError):
            summarize(self.folders, [self.folders[0]])

    def test_extra_series(self):
        from peer_paths import summarize
        from shutil import copytree
        extra = self.folders[0].with_name('extra')
        copytree(self.folders[0], extra)
        copytree(self.folders[0].with_name('1-end'), extra.with_name('extra-end'))
        self.assertEqual(summarize(self.folders, [extra])[(2,1,3)], (4,4))
