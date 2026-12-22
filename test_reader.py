from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import reader


class ReaderTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.ip = "192.0.2.1"
        self.payload = ("===resource===\r\n version: 7.16\r\n===routerboard===\r\n"
                        " serial-number: TESTONLY\r\n" + "".join(
                            f"==={key}===\r\n" for key in list(reader.SECTIONS)[2:]) +
                        "0 comment=\"/system reboot\"\r\n===end===\r\n").encode()

    @patch("reader.subprocess.run")
    def test_local_only(self, run):
        for ip, user in [(self.ip, "-V"), (self.ip, "u;rm"), ("224.0.0.1", "u"),
                         ("example.org", "u"), ("192.0.2.1;echo", "u")]:
            with self.assertRaises(ValueError):
                reader.audit(ip, user, self.base)
        run.assert_not_called()

    @patch("reader.subprocess.run")
    def test_reject_private_symlink(self, run):
        (self.base / "private").symlink_to(self.base)
        with self.assertRaises(ValueError):
            reader.audit(self.ip, "u", self.base)
        run.assert_not_called()

    @patch("reader.subprocess.run")
    def test_reject_public_directory(self, run):
        folder = self.base / "private"
        folder.mkdir()
        folder.chmod(0o755)
        with self.assertRaises(ValueError):
            reader.audit(self.ip, "u", self.base)
        run.assert_not_called()

    @patch("reader.subprocess.run")
    def test_read(self, run):
        run.return_value.stdout = self.payload
        path = reader.audit(self.ip, "u", self.base)
        self.assertEqual(path.read_bytes(), self.payload)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
        args = run.call_args.args[0]
        self.assertFalse(run.call_args.kwargs.get("shell"))
        for option in ("StrictHostKeyChecking=yes", "ForwardAgent=no",
                       "ControlPath=none", "ClearAllForwardings=yes"):
            self.assertIn("-o" + option, args)
        self.assertEqual(args[-2], "u@" + self.ip)
        for line in args[-1].split("; "):
            self.assertRegex(line, r'^(:put "===[a-z0-9]+==="|/[a-z0-9 /-]+ print( terse without-paging)?)$')
        self.assertNotEqual(path, reader.audit(self.ip, "u", self.base))

    @patch("reader.subprocess.run")
    def test_bad_reply(self, run):
        for raw in (self.payload[:-10], self.payload.replace(b"version:", b""),
                    self.payload + b"failure: TESTONLY", b"===resource===\n" + self.payload):
            run.return_value.stdout = raw
            with self.assertRaises(ValueError):
                reader.audit(self.ip, "u", self.base)
        for exc in (subprocess.CalledProcessError(1, "ssh", stderr=b"TESTONLY"),
                    subprocess.TimeoutExpired("ssh", 100)):
            run.side_effect = exc
            with self.assertRaises(ValueError) as cm:
                reader.audit(self.ip, "u", self.base)
            self.assertNotIn("TESTONLY", str(cm.exception))
        self.assertFalse(list((self.base / "private").iterdir()))
