import unittest
from ping_report import measure


class PingReport(unittest.TestCase):
    def test_late_and_duplicate(self):
        log = "".join(f"[{t}] reply icmp_seq={s} time=1 ms\n"
                      for t, s in [(1, 1), (5, 3), (5.1, 2), (5.2, 3)])
        self.assertEqual(measure(log + "4 packets transmitted,"),
                         dict(sent=4, received=3, duplicates=1, lost=[4], gaps=[4.0]))

    def test_incomplete(self):
        with self.assertRaises(ValueError):
            measure("[1] reply icmp_seq=1 time=1 ms")

    def test_cycles(self):
        from ping_report import summarize_cycles
        log = "".join(f"[{t}] reply icmp_seq={s} time=1 ms\n"
                      for t, s in [(1, 1), (4, 3), (4.1, 2), (5.1, 4)])
        report = summarize_cycles([log + "5 packets transmitted,"] * 2)
        self.assertEqual(report["lost"], 2)
        self.assertEqual(report["radio"]["median"], 3)
        self.assertEqual(report["ethernet"]["median"], 1)
        with self.assertRaises(ValueError):
            summarize_cycles([log.replace("[5.1]", "[4.2]") + "5 packets transmitted,"])
