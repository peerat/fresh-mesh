import re
import unittest
from unittest.mock import patch
from safe_probe import probe


class Terminal:
    def __init__(self, data, alive=True):
        self.data = data
        self.alive = alive

    def isalive(self):
        return self.alive

    def send(self, command):
        self.command = command

    def expect(self, pattern, timeout):
        found = re.search(pattern, self.data)
        if not found:
            raise TimeoutError
        self.data = self.data[found.end():]


class Probe(unittest.TestCase):
    @patch('safe_probe.secrets.randbelow', return_value=42)
    def test_answer(self, _):
        t = Terminal(b'\r\n\r10000043\r\n\r] <SAFE> ')
        probe(t)
        self.assertEqual(t.command, b':put (10000042+1)\r')

    @patch('safe_probe.secrets.randbelow', return_value=42)
    def test_reject_echo_and_stale_prompts(self, _):
        for raw in [b':put (10000042+1)\r\n<SAFE>', b'\r10000044\r<SAFE>',
                    b'<SAFE>\n10000043\n] > ', b'\r10000043\r']:
            with self.assertRaises(TimeoutError):
                probe(Terminal(raw))
        with self.assertRaises(ConnectionError):
            probe(Terminal(b'', False))
