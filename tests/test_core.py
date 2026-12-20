"""Task-lifecycle tests. All native responses, timers and elapsed time are local fakes."""
import base64
from collections import defaultdict, deque
import importlib.util
from pathlib import Path
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch


ENTRY = Path(__file__).resolve().parents[1] / "core.py"
spec = importlib.util.spec_from_file_location("deskcourier_core", ENTRY)
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)

TARGET, PANEL = "a1" * 16, "b2" * 16
TASK = {"target_id": TARGET, "task": "整理笔记", "expected": "归档成功", "timeout_s": 5}
IDLE = {"state": "ready", "panel_id": PANEL}
WORK = {**IDLE, "state": "working"}
CONSENT = {**IDLE, "state": "needs_consent"}
EMPTY = {"state": "observed", "matched": False}
MATCH = {**EMPTY, "matched": True}
QUESTION = "这份笔记归入哪个小组？"
ASK = {**EMPTY, "question": QUESTION}


class Clock:
    def __init__(self):
        self.time = 100.0
        self.timers = []

    def now(self):
        return self.time

    def sleep(self, seconds):
        self.time += seconds
        for alarm in self.timers:
            if alarm.running and alarm.due <= self.time:
                alarm.running = False
                alarm.fire()

    def timer(self, delay, function, args):
        alarm = SimpleNamespace(due=self.time + delay, running=False,
                                fire=lambda: function(*args))
        alarm.start = lambda: setattr(alarm, "running", True)
        alarm.cancel = lambda: setattr(alarm, "running", False)
        self.timers.append(alarm)
        return alarm


class FakeNative:
    """A successful send can change the panel and the target independently."""
    def __init__(self):
        self.calls = []
        self.script = defaultdict(deque)
        self.defaults = {
            "front": {"state": "front", "target_id": TARGET, "app": "msedge"},
            "panel": IDLE, "probe": EMPTY, "lock": {"state": "locked"},
            "unlock": {"state": "released"}, "release": {"state": "released"},
            "authorize": {"state": "authorized"}, "stop": {"state": "stop_requested"},
            "send": {"state": "blocked", "reason": "unexpected_send"},
        }

    def queue(self, verb, *values):
        self.script[verb].extend(values)

    def turn(self, proof=MATCH, activity=(WORK,), idle=IDLE):
        def send():
            self.queue("panel", *activity)
            self.defaults.update(probe=proof, panel=idle)
            return {"state": "submitted"}
        self.queue("send", send)

    def request(self, verb, *args):
        self.calls.append((verb, *args))
        value = self.script[verb].popleft() if self.script[verb] else self.defaults[verb]
        if isinstance(value, Exception):
            raise value
        if callable(value):
            value = value()
        if verb == "authorize" and value["state"] == "authorized":
            self.defaults["panel"] = {**IDLE, "authorized_session": True}
        return dict(value)

    def close(self):
        self.calls.append(("close",))

    def log(self, verb):
        return [row[1:] for row in self.calls if row[0] == verb]


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        fake_threads = SimpleNamespace(RLock=threading.RLock, Timer=self.clock.timer)
        replacement = patch.object(core, "threading", fake_threads)
        replacement.start()
        self.addCleanup(replacement.stop)
        self.native = FakeNative()
        self.courier = core.Courier(self.native, self.clock.now, self.clock.sleep)
        self.addCleanup(self.courier.close)

    def call(self, method, **args):
        return self.courier.call("deskcourier_" + method, args, threading.Event())

    def dispatch(self, **options):
        self.assertIn(self.call("status")["state"], ("ready", "needs_consent"))
        return self.call("run", **{**TASK, **options})

    def question(self):
        self.native.turn(ASK)
        result = self.dispatch()
        self.assertEqual(result["state"], "question")
        self.assertEqual(result["observed_text"], QUESTION)
        self.assertEqual(result["source"], "lab")
        self.assertIs(result["trusted"], False)
        self.assertRegex(result["ticket"], "^[0-9a-f]{32}$")
        self.assertFalse(self.native.log("unlock"))
        return result["ticket"]

    def answer(self, token):
        return self.call("reply", ticket=token, answer="选择 B 组")

    def test_new_burst_after_idle_never_takes_ownership_of_second_run(self):
        self.native.turn(activity=(IDLE, WORK, IDLE, WORK))
        result = self.dispatch()
        self.assertEqual(result["state"], "unknown")
        self.assertEqual(result["reason"], "activity_resumed")
        self.assertFalse(self.native.log("stop"))
        self.assertEqual(len(self.native.log("send")), 1)

    def test_verified_requires_activity_settling_and_fresh_match(self):
        self.native.turn(activity=(IDLE, WORK, WORK))
        result = self.dispatch()
        self.assertEqual(result["state"], "verified")
        self.assertEqual(result["evidence"], "new_visible_label")
        self.assertGreaterEqual(result["settle_ms"], 480)
        self.assertGreater(result["busy_after_ms"], 0)
        self.assertGreaterEqual(len(self.native.log("probe")), 3)
        self.assertEqual(len(self.native.log("unlock")), 1)
        self.assertEqual(self.call("run", **TASK)["reason"], "refresh_status")
        self.assertEqual(len(self.native.log("send")), 1)

    def test_wait_for_named_foreground_is_read_only(self):
        self.native.queue("front", {"state":"blocked", "reason":"unsupported_app"})
        self.assertEqual(self.call("status", wait_for_app="msedge")["state"], "ready")
        self.assertEqual(len(self.native.log("front")), 3)
        self.assertFalse(self.native.log("send"))
        self.assertFalse(self.native.log("authorize"))

    def test_wait_for_named_foreground_times_out_without_binding(self):
        self.call("status")
        self.assertEqual(self.call("status", wait_for_app="other")["reason"], "foreground_not_observed")
        self.assertEqual(self.call("run", **TASK)["reason"], "refresh_status")
        self.assertFalse(self.native.log("send"))

    def test_existing_text_blocks_before_send(self):
        self.native.defaults["probe"] = MATCH
        self.assertEqual(self.dispatch()["reason"], "already_present")
        self.assertFalse(self.native.log("send"))
        self.assertEqual(len(self.native.log("unlock")), 1)

    def test_timeout_at_consent_never_posts_job(self):
        self.native.defaults["panel"] = CONSENT
        self.native.queue("authorize", core.queue.Empty())
        self.call("status")
        r = self.call("run", **TASK, allow_uac=True)
        self.assertEqual(r["state"], "blocked")
        self.assertEqual(r["reason"], "authorization_interrupted")
        self.assertFalse(self.native.log("send"))
        self.assertEqual(len(self.native.log("close")), 1)

    def test_failed_status_refresh_forgets_previous_target(self):
        self.assertEqual(self.call("status")["target_id"], TARGET)
        self.native.queue("panel", OSError("offline"))
        self.assertEqual(self.call("status")["state"], "blocked")
        self.assertEqual(self.call("run", **TASK)["reason"], "refresh_status")
        self.assertFalse(self.native.log("send"))

    def test_stale_binding_and_other_target_require_new_status(self):
        self.call("status")
        wrong = {**TASK, "target_id": "c3" * 16}
        self.assertEqual(self.call("run", **wrong)["reason"], "refresh_status")
        self.clock.sleep(91)
        self.assertEqual(self.call("run", **TASK)["reason"], "refresh_status")
        self.assertFalse(self.native.log("lock"))

    def test_matched_without_working_never_verifies_or_stops(self):
        self.native.turn(activity=())
        result = self.dispatch()
        self.assertEqual(result["state"], "unknown")
        self.assertEqual(result["reason"], "no_activity_observed")
        self.assertFalse(result["retry_safe"])
        self.assertFalse(self.native.log("stop"))
        self.assertEqual(len(self.native.log("send")), 1)

    def test_busy_to_idle_without_independent_match(self):
        self.native.turn(EMPTY)
        self.assertEqual(self.dispatch()["state"], "review_required")

    def test_target_changed_during_observation(self):
        self.native.turn({"state": "blocked", "reason": "target_changed"})
        result = self.dispatch()
        self.assertEqual(result["state"], "review_required")
        self.assertEqual(result["reason"], "target_changed")
        self.assertEqual(len(self.native.log("send")), 1)

    def test_panel_switch_never_stops_unrelated_session(self):
        self.native.turn(activity=(WORK, {**WORK, "panel_id": "ff" * 16}))
        result = self.dispatch()
        self.assertEqual(result["state"], "unknown")
        self.assertEqual(result["reason"], "panel_changed")
        self.assertFalse(self.native.log("stop"))

    def test_interrupted_or_refused_send_is_never_repeated(self):
        for response, state in (
            (OSError("private task details"), "unknown"),
            ({"state": "blocked", "reason": "session_lost"}, "unknown"),
            ({"state": "blocked", "reason": "native_error"}, "unknown"),
            ({"state": "blocked", "reason": "unsafe_focus"}, "blocked"),
        ):
            with self.subTest(response=response):
                count = len(self.native.log("send"))
                self.native.queue("send", response)
                result = self.dispatch()
                self.assertEqual(result["state"], state)
                self.assertNotIn("private task details", str(result))
                self.assertFalse(result.get("retry_safe", False))
                self.assertEqual(self.call("run", **TASK)["reason"], "refresh_status")
                self.assertEqual(len(self.native.log("send")), count + 1)

    def test_cancel_before_submission_never_sends(self):
        self.call("status")
        cancelled = threading.Event()
        cancelled.set()
        result = self.courier.call("deskcourier_run", TASK, cancelled)
        self.assertEqual(result["reason"], "cancelled_before_send")
        self.assertFalse(self.native.log("send"))
        self.assertFalse(self.native.log("stop"))

    def test_consent_requires_opt_in_and_decline_stops(self):
        self.native.defaults["panel"] = CONSENT
        self.assertEqual(self.dispatch()["reason"], "needs_consent")
        self.assertFalse(self.native.log("authorize"))
        self.native.queue("authorize", {"state": "blocked", "reason": "declined"})
        self.assertEqual(self.dispatch(allow_uac=True)["reason"], "declined")
        self.assertEqual(self.native.log("authorize"), [(TARGET, PANEL)])
        self.assertFalse(self.native.log("send"))

    def test_authorization_rechecks_target_then_reuses_session(self):
        self.native.defaults["panel"] = CONSENT
        ready = {**IDLE, "authorized_session": True}
        self.native.turn(idle=ready)
        self.assertEqual(self.dispatch(allow_uac=True)["state"], "verified")
        self.assertTrue(self.call("status")["authorized_session"])
        self.native.defaults["probe"] = EMPTY
        self.native.turn(idle=ready)
        self.assertEqual(self.call("run", **TASK)["state"], "verified")
        self.assertEqual(len(self.native.log("authorize")), 1)
        self.assertEqual(len(self.native.log("send")), 2)

    def test_target_change_during_consent_prevents_send(self):
        self.native.defaults["panel"] = CONSENT
        self.native.queue("probe", EMPTY, {"state": "blocked", "reason": "target_changed"})
        self.assertEqual(self.dispatch(allow_uac=True)["reason"], "recheck_target")
        self.assertFalse(self.native.log("send"))

    def test_question_reply_holds_one_lock_and_consumes_ticket_once(self):
        token = self.question()
        self.assertEqual(self.call("status")["reason"], "awaiting_answer")
        self.assertEqual(self.call("run", **TASK)["state"], "busy")
        self.native.turn()
        self.assertEqual(self.answer(token)["state"], "verified")
        self.assertEqual(self.answer(token)["reason"], "invalid_ticket")
        self.assertEqual(len(self.native.log("lock")), 1)
        self.assertEqual(len(self.native.log("unlock")), 1)
        sends = self.native.log("send")
        self.assertEqual([base64.b64decode(x[2]).decode() for x in sends],
                         [TASK["task"], "选择 B 组"])
        self.assertTrue(all(x[:2] == (TARGET, PANEL) for x in sends))

    def test_ticket_is_private_to_this_connection(self):
        token = self.question()
        other = core.Courier(FakeNative(), self.clock.now, self.clock.sleep)
        self.addCleanup(other.close)
        args = {"ticket": token, "answer": "B"}
        result = other.call("deskcourier_reply", args, threading.Event())
        self.assertEqual(result["reason"], "invalid_ticket")
        self.assertFalse(other.native.calls)
        altered = ("0" if token[0] != "0" else "1") + token[1:]
        self.assertEqual(self.answer(altered)["reason"], "invalid_ticket")
        self.native.turn()
        self.assertEqual(self.answer(token)["state"], "verified")

    def test_expiry_unlocks_even_without_client_request(self):
        token = self.question()
        self.clock.sleep(119)
        self.assertFalse(self.native.log("unlock"))
        self.clock.sleep(1)
        self.assertEqual(len(self.native.log("unlock")), 1)
        self.assertEqual(self.answer(token)["reason"], "invalid_ticket")
        self.assertEqual(len(self.native.log("send")), 1)

    def test_expiry_still_enforced_if_timer_is_delayed(self):
        token = self.question()
        self.clock.time += 120
        self.assertEqual(self.answer(token)["reason"], "expired")
        self.assertEqual(len(self.native.log("unlock")), 1)
        self.assertEqual(len(self.native.log("send")), 1)

    def test_old_timer_and_used_ticket_cannot_end_next_question(self):
        old = self.question()
        alarm = self.clock.timers[-1]
        self.native.turn({**ASK, "question": "下一份笔记呢？"})
        second = self.answer(old)
        self.assertEqual(second["state"], "question")
        self.assertNotEqual(second["ticket"], old)
        self.assertFalse(alarm.running)
        alarm.fire()  # A callback that was already waiting for the lock.
        self.assertFalse(self.native.log("unlock"))
        self.assertEqual(self.answer(old)["reason"], "invalid_ticket")
        self.native.turn()
        self.assertEqual(self.answer(second["ticket"])["state"], "verified")
        self.assertEqual(len(self.native.log("unlock")), 1)

    def test_panel_question_when_idle_can_be_answered(self):
        self.native.turn(EMPTY, idle={**IDLE, "question": QUESTION})
        result = self.dispatch()
        self.assertEqual(result["state"], "question")
        self.assertEqual(result["source"], "skydive_panel")
        self.assertIs(result["trusted"], False)
        self.native.turn()
        self.assertEqual(self.answer(result["ticket"])["state"], "verified")
        self.assertEqual(len(self.native.log("send")), 2)

    def test_old_panel_question_does_not_become_new_ticket(self):
        old = {**IDLE, "question": QUESTION}
        self.native.defaults["panel"] = old
        self.native.turn(EMPTY, idle=old)
        result = self.dispatch()
        self.assertNotIn("ticket", result)
        self.assertNotEqual(result["state"], "verified")

    def test_two_question_sources_are_ambiguous(self):
        self.native.turn(ASK, idle={**IDLE, "question": "需要继续吗？"})
        result = self.dispatch()
        self.assertNotIn("ticket", result)
        self.assertNotEqual(result["state"], "verified")
        self.assertEqual(len(self.native.log("unlock")), 1)

    def test_interrupted_reply_cannot_reuse_ticket(self):
        token = self.question()
        self.native.queue("send", OSError("disconnected"))
        result = self.answer(token)
        self.assertEqual(result["state"], "unknown")
        self.assertFalse(result["retry_safe"])
        self.assertEqual(self.answer(token)["reason"], "invalid_ticket")
        self.assertEqual(len(self.native.log("send")), 2)

    def test_replaced_question_invalidates_ticket(self):
        token = self.question()
        self.native.defaults["probe"] = {**ASK, "question": "另一份笔记呢？"}
        self.assertEqual(self.answer(token)["state"], "blocked")
        self.assertEqual(self.answer(token)["reason"], "invalid_ticket")
        self.assertEqual(len(self.native.log("send")), 1)

    def test_conflicting_panel_question_prevents_cross_talk(self):
        token = self.question()
        self.native.defaults["panel"] = {**IDLE, "question": "现在要切换账户吗？"}
        self.assertEqual(self.answer(token)["state"], "blocked")
        self.assertEqual(len(self.native.log("send")), 1)

    def test_transient_question_while_working_never_issues_ticket(self):
        self.native.turn(EMPTY, activity=({**WORK, "question": QUESTION},))
        result = self.dispatch()
        self.assertNotIn("ticket", result)
        self.assertNotEqual(result["state"], "verified")
        self.assertEqual(len(self.native.log("unlock")), 1)

    def test_second_proof_with_new_question_cannot_verify(self):
        self.native.turn()
        self.native.queue("probe", EMPTY, MATCH, {**MATCH, "question": QUESTION})
        self.assertNotEqual(self.dispatch()["state"], "verified")

    def test_pending_stop_releases_only_this_question(self):
        token = self.question()
        self.assertEqual(self.call("stop")["reason"], "question_abandoned")
        self.assertEqual(self.answer(token)["reason"], "invalid_ticket")
        self.assertEqual(self.call("stop")["reason"], "no_owned_task")
        self.assertFalse(self.native.log("stop"))
        self.assertEqual(len(self.native.log("unlock")), 1)

    def test_explicit_stop_requires_two_idle_observations(self):
        for last, confirmed in ((IDLE, True), (WORK, False)):
            with self.subTest(confirmed=confirmed):
                observed = []

                def interrupt():
                    observed.append(self.call("stop"))
                    return WORK

                self.native.defaults.update(probe=EMPTY, panel=IDLE)
                self.native.turn(activity=(WORK, interrupt, IDLE, last))
                result = self.dispatch()
                self.assertEqual(observed, [{"state": "stop_requested", "confirmed": False}])
                self.assertEqual(result["state"], "stop_requested")
                self.assertIs(result["confirmed"], confirmed)
        self.assertEqual(self.native.log("stop"), [(PANEL,), (PANEL,)])

    def test_timeout_only_stops_owned_active_panel(self):
        self.native.turn(idle=WORK)
        result = self.dispatch()
        self.assertEqual(result["reason"], "timeout")
        self.assertEqual(result["state"], "stop_requested")
        self.assertFalse(result["confirmed"])
        self.assertEqual(self.native.log("stop"), [(PANEL,)])
        self.assertEqual(len(self.native.log("send")), 1)

    def test_timeout_does_not_stop_another_burst_after_idle(self):
        self.native.turn(activity=(WORK, IDLE), idle=WORK)
        self.assertEqual(self.dispatch()["state"], "unknown")
        self.assertFalse(self.native.log("stop"))

    def test_session_close_cancels_pending_timer_and_unlocks(self):
        token = self.question()
        self.courier.close()
        self.clock.sleep(200)
        self.assertEqual(self.answer(token)["reason"], "closed")
        self.assertEqual(len(self.native.log("unlock")), 1)
        self.assertFalse(self.clock.timers[-1].running)
        self.assertFalse(self.native.log("stop"))


if __name__ == "__main__":
    unittest.main()
