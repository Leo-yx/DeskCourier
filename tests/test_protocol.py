"""Protocol tests. No real courier, UAC, Skydive or desktop access."""
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import threading
import unittest

ENTRY = Path(__file__).resolve().parents[1] / "server.py"
spec = importlib.util.spec_from_file_location("deskcourier_server", ENTRY)
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)
TOKEN = "a6" * 16
TASK = {"target_id": TOKEN, "task": "独立测试 🧪"}
REPLY = {"ticket": TOKEN, "answer": "测试回答"}


def request(number, method, **params):
    msg = {"jsonrpc": "2.0", "method": method, "params": params}
    if number is not None:
        msg["id"] = number
    return msg


def init(version="2025-11-25"):
    return request(0, "initialize", protocolVersion=version, capabilities={},
                   clientInfo={"name": "offline-test", "version": "1"})


def call(number, name, args):
    return request(number, "tools/call", name="deskcourier_" + name, arguments=args)


def frame(message):
    return json.dumps(message, ensure_ascii=False).encode() + b"\n"


class FakeCourier:
    def __init__(self):
        self.calls = []
        self.started = threading.Event()
        self.cancel = None
        self.block = False
        self.closed = 0

    def call(self, name, args, cancel):
        self.calls.append((name, args))
        if name == "deskcourier_stop":
            self.cancel.set()
            return {"state": "stop_requested"}
        if name == "deskcourier_status":
            return {"state": "ready", "label": "测试窗口"}
        if name in server.LONG_CALLS:
            self.cancel = cancel
            self.started.set()
            if self.block:
                cancel.wait(3)
                return {"state": "review_required"}
        return {"state": "verified"}

    def close(self):
        self.closed += 1


class TestProtocol(unittest.TestCase):
    def setUp(self):
        self.backend = FakeCourier()
        self.out = io.BytesIO()
        self.session = server.Session(self.backend, self.out)
        self.send = self.session.dispatch

    def messages(self):
        return [json.loads(line) for line in self.out.getvalue().splitlines()]

    def ready(self, version="2025-11-25"):
        self.send(init(version))
        self.send(request(None, "notifications/initialized"))

    def join(self):
        self.session.worker.join(1)
        self.assertFalse(self.session.worker.is_alive())

    def test_negotiation(self):
        for offered, accepted in [("2025-06-18", "2025-06-18"), ("2025-11-25", "2025-11-25"),
                                  ("unknown", "2025-11-25")]:
            out = io.BytesIO()
            server.Session(self.backend, out).dispatch(init(offered))
            self.assertEqual(json.loads(out.getvalue())["result"]["protocolVersion"], accepted)

    def test_handshake_and_tools(self):
        self.send(call(9, "status", {}))
        self.ready()
        self.send(request("p", "ping"))
        self.send(request(2, "tools/list"))
        self.send(request(3, "unknown"))
        rejected, hello, ping, listing, unknown = self.messages()
        self.assertEqual(rejected["error"]["code"], -32002)
        self.assertEqual(hello["result"]["capabilities"], {"tools": {}})
        self.assertEqual(ping, {"jsonrpc": "2.0", "id": "p", "result": {}})
        tools = {item["name"]: item["inputSchema"] for item in listing["result"]["tools"]}
        self.assertEqual(set(tools), {"deskcourier_" + n for n in ("status", "run", "reply", "stop", "release")})
        self.assertTrue(all(s["additionalProperties"] is False for s in tools.values()))
        self.assertEqual(tools["deskcourier_reply"]["required"], ["ticket", "answer"])
        self.assertEqual(tools["deskcourier_run"]["required"], ["target_id", "task"])
        self.assertEqual(unknown["error"]["code"], -32601)
        self.assertEqual(self.backend.calls, [])

    def test_framing_and_recovery(self):
        bad = [b"\xff\n", b"NaN\n", b'{"a":1,"a":2}\n', b'"\\ud800"\n',
               b"[" * 1500 + b"]" * 1499 + b"\n", b"bad json\n",
               b" " * (server.MAX_FRAME + 1) + frame(call(1, "status", {}))]
        self.session.serve(io.BytesIO(b"".join(bad) + frame(request(2, "ping")) + b"{}"))
        replies = self.messages()
        self.assertEqual(len(replies), len(bad) + 2)
        self.assertEqual(replies[-2]["result"], {})
        for item in replies[:-2] + replies[-1:]:
            self.assertEqual(item["error"]["code"], -32700)
        self.assertEqual(self.backend.calls, [])
        self.assertEqual(self.backend.closed, 1)

    def test_bad_calls_and_notifications_never_execute(self):
        self.ready()
        self.send(call(None, "run", TASK))
        self.send(call(1, "other", {}))
        self.send(call(2, "status", []))
        self.send(call(True, "status", {}))
        self.send(request(3, "tools/call", name="deskcourier_status", arguments={}, extra=0))
        self.send({**call(4, "status", {}), "result": {}})
        self.assertEqual([r["error"]["code"] for r in self.messages()[1:]],
                         [-32602, -32602, -32600, -32602, -32600])
        self.assertEqual(self.backend.calls, [])

    def test_invalid_arguments(self):
        self.ready()
        invalid = [("status", {"a": 1}), ("release", {"force": True}), ("stop", {"id": 2}),
                   ("run", {}), ("run", {**TASK, "allow_uac": 1}), ("run", {**TASK, "extra": 1}),
                   ("reply", {**REPLY, "ticket": TOKEN[:-1]}), ("reply", {**REPLY, "answer": "z" * 241}),
                   ("reply", {**REPLY, "allow_uac": None})]
        for key, values in {"task": ["", "  ", "x" * 481, "a\nb", "\r", "a\u2028b", "a\x00b", 7],
                            "timeout_s": [4, 181, 5.5, 6.0, True, "10", None],
                            "target_id": [TOKEN.upper(), TOKEN + "\n", "j" * 32],
                            "expected": ["", None, "a" * 121, "a\u0085b"]}.items():
            invalid.extend(("run", {**TASK, key: val}) for val in values)
        for number, (name, args) in enumerate(invalid, 1):
            self.send(call(number, name, args))
        self.assertEqual(self.backend.calls, [])
        self.assertEqual(len(self.messages()), len(invalid) + 1)
        for reply in self.messages()[1:]:
            self.assertTrue(reply["result"]["isError"])
            self.assertEqual(reply["result"]["structuredContent"]["reason"], "invalid_arguments")

    def test_utf8_and_boundaries(self):
        self.ready()
        self.send(call(1, "status", {}))
        self.assertIn("测试窗口".encode(), self.out.getvalue())
        self.send(call(2, "run", TASK))
        self.join()
        self.assertEqual(self.backend.calls[-1][1], {**TASK, "timeout_s": 60, "allow_uac": False})
        for number, timeout in ((3, 5), (4, 180)):
            args = {**TASK, "task": "字" * 480, "expected": "文" * 120, "timeout_s": timeout, "allow_uac": True}
            self.send(call(number, "run", args))
            self.join()
            self.assertEqual(self.backend.calls[-1][1], args)
        self.send(call(5, "reply", {**REPLY, "answer": "a" * 240}))
        self.join()
        self.assertIs(self.backend.calls[-1][1]["allow_uac"], False)
        self.send(call(6, "release", {}))
        for message in self.messages()[1:]:
            result = message["result"]
            self.assertEqual(json.loads(result["content"][0]["text"]), result["structuredContent"])
            self.assertFalse(result["isError"])

    def start_slow_job(self):
        self.ready()
        self.backend.block = True
        self.send(call(1, "run", TASK))
        self.assertTrue(self.backend.started.wait(1))

    def test_concurrent_stop_and_busy(self):
        self.start_slow_job()
        self.send(request(2, "ping"))
        self.send(call(3, "reply", REPLY))
        self.send(call(4, "status", {}))
        self.send(call(5, "stop", {}))
        self.join()
        results = {r["id"]: r["result"] for r in self.messages()[1:]}
        self.assertEqual(results[2], {})
        self.assertTrue(results[3]["isError"])
        self.assertEqual([results[i]["structuredContent"]["state"] for i in (1, 3, 4, 5)],
                         ["review_required", "busy", "ready", "stop_requested"])
        self.assertEqual(len(self.backend.calls), 3)

    def test_cancel_by_id_only(self):
        self.start_slow_job()
        for ref in ("1", 9, True):
            self.send(request(None, "notifications/cancelled", requestId=ref))
        self.send(request(None, "notifications/cancelled", requestId=1, reason=42))
        self.send(request(None, "notifications/cancelled", requestId=1, extra=True))
        self.assertFalse(self.backend.cancel.is_set())
        self.send(request(None, "notifications/cancelled", requestId=1))
        self.join()
        self.assertTrue(self.backend.cancel.is_set())
        self.assertEqual([r["id"] for r in self.messages()], [0])

    def test_stop_while_backend_is_registering(self):
        self.ready()
        entered = threading.Event()
        def delayed_registration(name, args, cancel):
            if name == "deskcourier_stop":
                return {"state": "blocked", "reason": "no_owned_task"}
            entered.set()
            if not cancel.wait(0.8):
                return {"state": "unknown", "reason": "missed_cancellation"}
            return {"state": "blocked", "reason": "cancelled_before_send"}
        self.backend.call = delayed_registration
        self.send(call(1, "run", TASK))
        self.assertTrue(entered.wait(1))
        self.send(call(2, "stop", {}))
        self.join()
        results = {r["id"]: r["result"]["structuredContent"] for r in self.messages()[1:]}
        self.assertEqual(results[1]["reason"], "cancelled_before_send")
        self.assertEqual(results[2], {"state": "stop_requested", "confirmed": False})

    def test_eof_cancels_and_closes(self):
        self.start_slow_job()
        self.session.serve(io.BytesIO())
        self.join()
        self.assertTrue(self.backend.cancel.is_set())
        self.assertEqual(self.backend.closed, 1)
        self.assertEqual(len(self.messages()), 1)

    def test_exceptions_do_not_disclose_payload(self):
        def fail(*args):
            raise OSError("fake-secret: " + repr(args))
        self.backend.call = fail
        self.ready()
        self.send(call(1, "status", {}))
        self.send(call(2, "run", TASK))
        self.join()
        for item in self.messages()[1:]:
            self.assertEqual(item["result"]["structuredContent"]["state"], "unknown")
            self.assertTrue(item["result"]["isError"])
        self.assertNotIn(b"fake-secret", self.out.getvalue())
        self.assertNotIn(TASK["task"].encode(), self.out.getvalue())

    def test_isolated_cli_with_fake_core(self):
        code = """
import runpy,sys,types
class Fake:
    def call(self,name,args,cancel):
        assert name == 'deskcourier_status' and not args
        return {'state':'ready'}
    def close(self): pass
sys.modules['core'] = types.SimpleNamespace(Courier=Fake)
sys.argv.pop(0)
runpy.run_path(sys.argv[0],run_name='__main__')
"""
        cmd = [sys.executable, "-I", "-S", "-B", "-c", code, str(ENTRY)]
        status = subprocess.run(cmd + ["--status"], capture_output=True, timeout=5, check=True)
        self.assertEqual(json.loads(status.stdout), {"state": "ready"})
        data = frame(init()) + frame(request(None, "notifications/initialized")) + frame(call(1, "status", {}))
        proc = subprocess.run(cmd, input=data, capture_output=True, timeout=5, check=True)
        self.assertEqual(proc.stderr, b"")
        hello, reply = map(json.loads, proc.stdout.splitlines())
        self.assertEqual(hello["id"], 0)
        self.assertEqual(reply["result"]["structuredContent"]["state"], "ready")

    def test_offline_check(self):
        cmd = [sys.executable, "-I", "-S", "-B", str(ENTRY), "--check"]
        proc = subprocess.run(cmd, capture_output=True, timeout=5, check=True)
        result = json.loads(proc.stdout)
        self.assertTrue(result["ok"])
        self.assertFalse(result["desktop_checked"])
        self.assertEqual(result["tools"], list(server.SCHEMAS))
        self.assertEqual(proc.stderr, b"")


if __name__ == "__main__":
    unittest.main()
