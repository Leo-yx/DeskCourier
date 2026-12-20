"""MCP -> real lifecycle -> loopback lab. Only the Windows/UI actor is simulated."""
import base64
import io
import json
import re
import threading
import unittest

import test_bench as page
import test_core as state
import test_protocol as mcp


class BrowserDouble:
    def __init__(self, url):
        self.url = url
        self.html = page.request(url)[1]
        self.actions = []
        self.working = self.lock = False

    def close(self):
        pass

    def click(self, **form):
        status, html, _ = page.request(self.url, dict(form, ticket=page.ticket(self.html)))
        if status != 200:
            raise AssertionError("Lab refused the action")
        self.html = html

    def request(self, action, *args):
        if action == "lock":
            if self.lock:
                return {"state": "busy"}
            self.lock = True
            return {"state": "locked"}
        if action == "unlock":
            self.lock = False
            return {"state": "released"}
        if action == "front":
            return {"state": "front", "app": "msedge", "target_id": state.TARGET}
        if action == "panel":
            running, self.working = self.working, False
            return state.WORK if running else state.IDLE
        if action == "probe":
            expected = base64.b64decode(args[1]).decode()
            result = {"state": "observed", "matched": ">" + expected + "</p>" in self.html}
            question = re.search(r">DC_QUESTION: ([^<]+)</p>", self.html)
            if question:
                result["question"] = question[1]
            return result
        if action == "send" and self.lock:
            task = base64.b64decode(args[2]).decode()
            self.actions.append(task)
            if task == "整理实验记录":
                self.click()
                self.click(course="1", kind="2")
            else:
                self.click(group=str(page.lab.GROUPS.index(task)))
            self.working = True
            return {"state": "submitted"}
        raise AssertionError("Unexpected operation")


class WireToLab(unittest.TestCase):
    def setUp(self):
        self.lab = page.lab.Exercise("question", "deskcourier")
        http = page.lab.LabServer(self.lab)
        self.addCleanup(http.server_close)
        thread = threading.Thread(target=http.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(http.shutdown)
        self.backend = BrowserDouble(http.origin + self.lab.path)
        sim = state.Clock()
        self.courier = state.core.Courier(self.backend, now=sim.now, sleep=sim.sleep)
        self.addCleanup(self.courier.close)
        self.out = io.BytesIO()
        self.server = mcp.server.Session(self.courier, self.out)
        self.server.dispatch(mcp.init())
        self.server.dispatch(mcp.request(None, "notifications/initialized"))
        self.n = 0

    def invoke(self, method, **args):
        self.n += 1
        self.server.dispatch(mcp.call(self.n, method, args))
        if self.server.worker:
            self.server.worker.join(2)
        message = json.loads(self.out.getvalue().splitlines()[-1])
        self.assertEqual(message["id"], self.n)
        return message["result"]["structuredContent"]

    def run_exercise(self, correct):
        target = self.invoke("status")["target_id"]
        event = self.invoke("run", target_id=target, expected=self.lab.expected, task="整理实验记录")
        self.assertEqual(event["source"], "lab")
        self.assertFalse(event["trusted"])
        self.assertEqual(event["observed_text"], page.lab.QUESTION.split(": ", 1)[1])
        self.assertTrue(self.backend.lock)
        self.assertEqual(self.backend.actions, ["整理实验记录"])
        choice = self.lab.answer if correct else next(i for i in page.lab.GROUPS if i != self.lab.answer)
        done = self.invoke("reply", ticket=event["ticket"], answer=choice)
        self.assertEqual(done["state"], "verified" if correct else "review_required")
        self.assertFalse(self.backend.lock)
        self.assertEqual(self.lab.result(0)["outcome"], "verified" if correct else "wrong_group")
        self.assertEqual(self.invoke("reply", ticket=event["ticket"], answer=choice)["state"], "blocked")
        self.assertEqual(self.backend.actions, ["整理实验记录", choice])

    def test_roundtrip(self):
        self.run_exercise(True)

    def test_wrong_answer_no_replay(self):
        self.run_exercise(False)
