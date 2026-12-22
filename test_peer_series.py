import unittest
from pathlib import Path
from unittest.mock import patch

from peer_series import direction, series


def sample(count=40):
    return ''.join(f'{i} 198.18.0.2 1400 64 2ms\n' for i in range(count)) + (
        f'sent={count} received={count} packet-loss=0%\n{count}')


class SeriesTest(unittest.TestCase):
    def test_good(self):
        self.assertEqual(direction(sample(), 2), 40)

    def test_wrong_run(self):
        for raw in (sample(39), sample().replace('1400', '64'),
                    sample().replace('198.18.0.2', '198.18.0.3')):
            with self.assertRaises(ValueError):
                direction(raw, 2)

    @patch('peer_series.triangle')
    def test_changed_path(self, inspect):
        inspect.side_effect = [dict(roots={1: 1}, alternate=[(2, 3)]),
                               dict(roots={1: 1}, alternate=[(1, 3)])]
        with self.assertRaisesRegex(ValueError, 'путь'):
            series(Path('.'), 'autoA')
        self.assertEqual(inspect.call_count, 2)

    def test_reject_extra_radio_in_star(self):
        from tempfile import TemporaryDirectory
        from peer_series import star_snapshot
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            for stem in ('1-2', '2-1', '1-3', '3-1', '2-3'):
                (folder / f'{stem}.txt').touch()
            with self.assertRaisesRegex(ValueError, 'только линии'):
                star_snapshot(folder)

    @patch('peer_series.star_snapshot')
    def test_star_pair_still_measured(self, inspect):
        inspect.return_value = dict(roots={1: 1}, alternate=[])
        with patch.object(Path, 'read_text', autospec=True,
                          side_effect=lambda path: sample().replace(
                              '198.18.0.2', '198.18.0.' + path.stem[-1])):
            scores = series(Path('.'), 'star1')
        self.assertEqual(scores[2, 3], (40, 40))
        self.assertEqual(inspect.call_count, 2)
