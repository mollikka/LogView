"""Regression checks adapted from the interactive Logview smoke tests."""

import errno
import fcntl
import os
from pathlib import Path
import pty
import select
import shlex
import signal
import struct
import subprocess
import sys
import termios
import time
import unittest

import logview


class FormattingTests(unittest.TestCase):
    def test_program_color_independent_of_python_hash_seed(self):
        palette = logview.PROGRAM_COLORS
        names = [f"program-{i}" for i in range(500)]
        expected = [logview.program_color(name, palette) for name in names]
        self.assertEqual(set(expected), set(palette))
        command = (
            "import sys; from logview import program_color, PROGRAM_COLORS; "
            "print([program_color(name, PROGRAM_COLORS) for name in sys.argv[1:]])"
        )
        result = subprocess.check_output(
            [sys.executable, "-c", command, *names],
            env=dict(os.environ, PYTHONHASHSEED="374"),
        )
        self.assertEqual(result.decode().strip(), str(expected))

    def test_program_prefix_color_preserves_message_style(self):
        name, plain, spans = logview.parse_line("\x1b[31m[alpha] start\x1b[0m", {})
        color = logview.program_color(name, logview.PROGRAM_COLORS)
        self.assertEqual(plain, "[alpha] start")
        self.assertEqual(logview.color_name(spans, color), [
            ("[", (1, -1, 0)), ("alpha", (color, -1, 0)), ("] start", (1, -1, 0)),
        ])

    def test_json_preserves_duplicate_keys_and_literal_spelling(self):
        raw = '[api] INFO [meta] {"x":[1,{"y":true}],"x":[],"n":1e2}'
        _, _, spans = logview.parse_line(raw, {})
        lines = ["".join(text for text, _ in row) for row in logview.pretty_spans(tuple(spans))]
        self.assertEqual(lines, [
            '[api] INFO [meta] {', '  "x": [', '    1,', '    {', '      "y": true',
            '    }', '  ],', '  "x": [],', '  "n": 1e2', '}',
        ])
        malformed = (("[api] {oops}", logview.DEFAULT),)
        self.assertEqual(logview.pretty_spans(malformed), (malformed,))


class TerminalTests(unittest.TestCase):
    def start_viewer(self, producer):
        path = Path(logview.__file__).resolve()
        command = f"{producer} | {shlex.quote(sys.executable)} {shlex.quote(str(path))}"
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
            os.environ["TERM"] = "xterm-256color"
            os.environ["PYTHONUTF8"] = "1"
            os.execl("/bin/sh", "sh", "-c", command)
        self.addCleanup(self.close_viewer)

    def close_viewer(self):
        os.close(self.fd)
        if self.pid is not None:
            try:
                os.killpg(self.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            os.waitpid(self.pid, 0)

    def expect(self, needle):
        output = b""
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if select.select([self.fd], [], [], 0.1)[0]:
                output += os.read(self.fd, 65536)
                if needle in output:
                    return output
        self.fail(f"Missing {needle!r} in terminal output {output!r}")

    def send(self, keys):
        os.write(self.fd, keys)

    def test_search_navigation_and_exit(self):
        self.start_viewer(r"printf '[beta] ready\n[alpha] start\nunprefixed line\n'")
        output = self.expect(b"Ctrl+C exit")
        if b"EOF" not in output:
            output += self.expect(b"EOF")
        self.assertLess(output.index(b"Unprefixed"), output.index(b"alpha", output.index(b"Unprefixed")))
        self.assertLess(output.index(b"alpha", output.index(b"Unprefixed")), output.rindex(b"beta"))
        self.send(b"/ready\n")
        output = self.expect(b"j JSON")
        self.assertIn("• ".encode(), output)
        self.assertIn(b"\x1b[38;5;245m", output)
        self.send(b"\t")
        self.expect(b"beta")
        self.send(b"\t")
        self.expect(b"All programs")
        self.send(b"qQ")
        time.sleep(0.2)
        pid, _ = os.waitpid(self.pid, os.WNOHANG)
        if pid:
            self.pid = None
            self.fail("Viewer exited after q or Q")
        self.send(b"\x03")
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            pid, status = os.waitpid(self.pid, os.WNOHANG)
            if pid:
                self.pid = None
                self.assertIn(os.waitstatus_to_exitcode(status), (130, -signal.SIGINT))
                return
            if select.select([self.fd], [], [], 0.1)[0]:
                try:
                    os.read(self.fd, 65536)
                except OSError as error:
                    if error.errno != errno.EIO:
                        raise
                    time.sleep(0.01)
        self.fail("Viewer did not exit after Ctrl+C")

    def test_wrap_and_json_toggles(self):
        payload = '[alpha] INFO {"nested":{"value":42},"long":"' + "word " * 20 + 'END"}'
        self.start_viewer(f"printf '%s\\n' {shlex.quote(payload)}")
        self.expect(b'"value":42')
        self.send(b"j")
        self.expect(b'"value": 42')
        self.send(b"j")
        self.expect(b'"value":42')
        self.send(b"w")
        self.expect(b'END"}')
