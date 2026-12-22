import unittest

from radio_events import events

HEADER = '1000000000\n2026-12-06\n00:00:06\n01:02:07\n'
LINE = (' 2026-12-05 23:59:58 wireless,info 02:FE:AC:CE:10:03@vpeer: '
        'disconnected, no beacons received, signal strength -34')


class Events(unittest.TestCase):
    def test_midnight(self):
        event, = events(HEADER + LINE)
        self.assertEqual(event, dict(utc='2001-09-09T01:46:32+00:00', peer=3,
                                     action='disconnected', reason='no beacons received', dbm=-34))

    def test_unrelated_and_unknown(self):
        self.assertFalse(list(events(HEADER + LINE.replace('@vpeer', '@wlan1'))))
        event, = events(HEADER + LINE.replace('no beacons received', 'private detail'))
        self.assertIsNone(event['reason'])
        self.assertNotIn('private', str(event))

    def test_stale(self):
        with self.assertRaises(ValueError):
            list(events(HEADER + LINE.replace('2026-12-05', '2026-12-01')))
