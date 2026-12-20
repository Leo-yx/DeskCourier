"""Isolated exercise checks. Only a fresh loopback socket and mock HTTP clients."""

import http.client
import importlib.util
import json
import re
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode, urlsplit

ENTRY = Path(__file__).resolve().parents[1] / "bench" / "lab.py"
spec = importlib.util.spec_from_file_location("deskcourier_lab", ENTRY)
lab = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lab)


def request(url, form=None, **headers):
    target = urlsplit(url)
    assert target.hostname == "127.0.0.1"
    connection = http.client.HTTPConnection(target.hostname, target.port, timeout=4)
    try:
        data = None
        if form is not None:
            data = urlencode(form)
            headers.setdefault("Content-Type", "application/x-www-form-urlencoded")
            headers.setdefault("Origin", "http://" + target.netloc)
        connection.request("POST" if data else "GET", target.path, data, headers)
        response = connection.getresponse()
        return response.status, response.read().decode(), response.headers
    finally:
        connection.close()


def ticket(page):
    return re.search('name="ticket" value="([a-f0-9]+)"', page)[1]


class ExerciseTests(unittest.TestCase):
    def setUp(self):
        self.ex = lab.Exercise("question", "deskcourier")
        self.server = lab.LabServer(self.ex)
        self.url = self.server.origin + self.ex.path
        thread = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join, 2)
        self.addCleanup(self.server.shutdown)

    def test_guardrails_and_no_advance(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        self.assertEqual(request(self.url + "/other")[0], 404)
        self.assertEqual(request(self.url, Host="foreign.test")[0], 404)
        start = {"ticket": self.ex.ticket}
        self.assertEqual(request(self.url, start, Origin="http://foreign.test")[0], 403)
        self.assertEqual(request(self.url, start, **{"Content-Type": "text/plain"})[0], 415)
        self.assertEqual(request(self.url, {"ticket": "z" * 500})[0], 400)
        self.assertEqual(request(self.url, {"ticket": "wrong"})[0], 409)
        self.assertEqual(request(self.url, list(start.items()) * 2)[0], 400)
        self.assertEqual(request(self.url, {**start, "group": "0"})[0], 400)
        self.assertIsNone(self.ex.started)
        self.assertIsNone(self.ex.result(None)["elapsed_ms"])

    def test_question_fresh_receipt_and_single_commit(self):
        status, page, headers = request(self.url)
        self.assertEqual(status, 200)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
        self.assertIn("<title>DeskCourier Lab</title>", page)
        self.assertNotIn("<script", page)
        self.assertNotIn(self.ex.expected, page)
        self.assertNotIn(lab.QUESTION, page)
        start = {"ticket": ticket(page)}
        status, page, _ = request(self.url, start)
        self.assertEqual(status, 200)
        self.assertEqual(request(self.url, start)[0], 409)
        self.assertNotIn(lab.QUESTION, page)
        _, page, _ = request(self.url, {"ticket": ticket(page), "course": "0", "kind": "2"})
        self.assertIn("分类有误", page)
        _, page, _ = request(self.url, {"ticket": ticket(page), "course": "1", "kind": "2"})
        self.assertEqual(page.count(">" + lab.QUESTION + "</p>"), 1)
        self.assertNotIn(self.ex.expected, page)
        self.assertNotIn("ANSWER=", page)
        self.assertNotIn(" checked", page)
        # Even the raw question page is identical for all three server-side answers.
        correct = self.ex.answer
        for letter in lab.GROUPS:
            self.ex.answer = letter
            self.assertEqual(request(self.url)[1], page)
        self.ex.answer = correct
        final = {"ticket": ticket(page), "group": str(lab.GROUPS.index(correct))}
        status, page, _ = request(self.url, final)
        self.assertEqual(status, 200)
        self.assertEqual(page.count(">" + self.ex.expected + "</p>"), 1)
        self.assertNotIn(lab.QUESTION, page)
        self.assertEqual(request(self.url, final)[0], 409)
        result = self.ex.result(2)
        self.assertEqual(result["attempts"], 2)
        self.assertEqual(result["outcome"], "verified")
        self.assertEqual(result["interventions"], 2)
        self.assertTrue(0 <= result["question_ms"] <= result["elapsed_ms"])
        self.assertEqual(set(result), {"mode", "runner", "outcome", "elapsed_ms",
                                      "question_ms", "attempts", "interventions"})

    def test_wrong_group_is_terminal_and_timer_excludes_setup(self):
        ex = self.ex
        index = lab.GROUPS.index(ex.answer)
        with patch.object(lab, "time") as clock:
            clock.monotonic.side_effect = [300, 301.25, 304]
            ex.submit({"ticket": ex.ticket})
            ex.submit({"ticket": ex.ticket, "course": "1", "kind": "2"})
            ex.submit({"ticket": ex.ticket, "group": str((index + 1) % 3)})
            self.assertEqual(ex.submit({"ticket": ex.ticket, "group": str(index)}), 409)
            result = ex.result(None)
        self.assertEqual(result["elapsed_ms"], 4000)
        self.assertEqual(result["question_ms"], 2750)
        self.assertEqual(result["outcome"], "wrong_group")
        self.assertNotIn(b"DC_DONE", ex.page())

    def test_skip_or_report_interventions(self):
        for values, expected in (([""], None), (["0"], 0), (["-1", "two", "3"], 3)):
            with patch("builtins.input", side_effect=values):
                self.assertEqual(lab.intervention_count(), expected)
        with patch("builtins.input", side_effect=EOFError):
            self.assertIsNone(lab.intervention_count())

    def test_cli_all_three_runners(self):
        for runner in ("computer-use", "skydive", "deskcourier"):
            for mode in ("basic", "question"):
                with self.subTest(runner=runner, mode=mode):
                    self.exercise_cli(mode, runner)

    def exercise_cli(self, mode, runner):
        cmd = [sys.executable, "-I", "-S", "-B", "-X", "utf8", str(ENTRY),
               "--mode", mode, "--runner", runner, "--no-prompt"]
        with subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, encoding="utf-8") as process:
            try:
                intro = [process.stdout.readline().strip() for _ in range(4)]
                self.assertTrue(intro[0].startswith("URL=http://127.0.0.1:"))
                self.assertTrue(intro[2].startswith("EXPECTED=DC_DONE "))
                url = intro[0].partition("=")[2]
                expected = intro[2].partition("=")[2]
                if mode == "question":
                    self.assertRegex(intro[3], r"^ANSWER=[ABC]$")
                    process.stdout.readline()
                else:
                    self.assertNotIn("ANSWER=", "".join(intro))
                _, page, _ = request(url)
                _, page, _ = request(url, {"ticket": ticket(page)})
                _, page, _ = request(url, {"ticket": ticket(page), "course": "1", "kind": "2"})
                if mode == "question":
                    self.assertIn(lab.QUESTION, page)
                    group = str(lab.GROUPS.index(intro[3][-1]))
                    _, page, _ = request(url, {"ticket": ticket(page), "group": group})
                self.assertIn(">" + expected + "</p>", page)
                stdout, stderr = process.communicate(timeout=5)
            finally:
                if process.poll() is None:
                    process.kill()
            self.assertEqual(process.returncode, 0, stderr)
            self.assertTrue(stdout.startswith("DC_RESULT "))
            result = json.loads(stdout.partition(" ")[2])
            self.assertEqual(result["runner"], runner)
            self.assertEqual(result["mode"], mode)
            self.assertEqual(result["outcome"], "verified")
            self.assertEqual(result["attempts"], 1)
            self.assertIsNone(result["interventions"])
            self.assertEqual(result["question_ms"] is None, mode == "basic")
            self.assertNotIn(expected, stdout)


if __name__ == "__main__":
    unittest.main()
