"""Windows-only smoke tests. No window lookup, tasks, consent or UI actions."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

EXE = Path(__file__).resolve().parents[1] / "native/DeskCourier.exe"


@unittest.skipUnless(sys.platform == "win32" and EXE.exists(), "compile native/build.ps1 on Windows first")
class LocalProtocol(unittest.TestCase):
    def start(self):
        proc = subprocess.Popen([str(EXE), "--stdio"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        self.addCleanup(self.stop, proc)
        return proc

    def stop(self, proc):
        proc.stdin.close()
        proc.wait(timeout=4)
        proc.stdout.close()

    def request(self, proc, line):
        proc.stdin.write(line + b"\n")
        proc.stdin.flush()
        return json.loads(proc.stdout.readline())

    def test_lock_handoff(self):
        a, b = self.start(), self.start()
        self.assertEqual(self.request(a, b"lock")["state"], "locked")
        self.assertEqual(self.request(b, b"lock")["state"], "busy")
        self.assertEqual(self.request(a, b"release")["reason"], "busy")
        self.assertEqual(self.request(a, b"unlock")["state"], "released")
        self.assertEqual(self.request(b, b"lock")["state"], "locked")

    def test_disconnect_releases_lease(self):
        a, b = self.start(), self.start()
        self.assertEqual(self.request(a, b"lock")["state"], "locked")
        a.stdin.close()
        self.assertEqual(a.wait(timeout=4), 0)
        self.assertEqual(self.request(b, b"lock")["state"], "locked")

    def test_refused_operations(self):
        proc = self.start()
        for line in (b"", b"click 44 44", b"stop a", b"send x y z",
                     b"open anything", b"authorize x y", b"forget", b"start"):
            with self.subTest(line=line):
                self.assertEqual(self.request(proc, line)["state"], "blocked")

    def test_oversized_frame_closes_pipe(self):
        proc = self.start()
        out, _ = proc.communicate(input=b"x" * 4097 + b"\nlock\n", timeout=5)
        self.assertFalse(out)
        self.assertNotEqual(proc.returncode, 0)
