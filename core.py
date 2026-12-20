"""DeskCourier task lifecycle. No network, screenshots, or prompt logging."""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import queue
import re
import secrets
import subprocess
import threading
import time
import unicodedata

READY = {"collapsed", "ready"}
POLL = 0.22
QUIET = 0.48
TICKET_LIFETIME = 120
BINARY = Path(__file__).resolve().parent / "native" / "DeskCourier.exe"


def blocked(reason):
    return {"state": "blocked", "reason": reason, "retry_safe": False}


def unknown(reason):
    return {"state": "unknown", "reason": reason, "retry_safe": False}


def field(text):
    return base64.b64encode(text.encode()).decode("ascii") if text else "-"


def clean(text, limit):
    return (isinstance(text, str) and 0 < len(text) <= limit and text == text.strip()
            and all(c.isprintable() and not unicodedata.category(c).startswith("C") for c in text))


class Native:
    """Use one bounded local stream. Only the explicit authorize verb can prompt for UAC."""
    def __init__(self):
        self.proc = None

    @staticmethod
    def _drain(stream, responses):
        try:
            while line := stream.readline(8193):
                if len(line) > 8192 or not line.endswith(b"\n"):
                    break
                responses.put(line)
        finally:
            responses.put(None)

    def request(self, *parts):
        if os.name != "nt":
            return blocked("windows_required")
        if not BINARY.is_file():
            return blocked("build_required")
        if self.proc is None:
            self.responses = queue.SimpleQueue()
            self.proc = subprocess.Popen([str(BINARY), "--stdio"], stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                         cwd=BINARY.parent, creationflags=subprocess.CREATE_NO_WINDOW)
            threading.Thread(target=self._drain, args=(self.proc.stdout, self.responses),
                             daemon=True).start()
        self.proc.stdin.write((" ".join(parts) + "\n").encode("ascii"))
        self.proc.stdin.flush()
        timeout = {"authorize": 150, "send": 12}.get(parts[0], 6)
        line = self.responses.get(timeout=timeout)
        if not line:
            raise OSError("disconnected")
        response = json.loads(line)
        if not isinstance(response, dict) or not isinstance(response.get("state"), str):
            raise ValueError
        return response

    def close(self):
        proc, self.proc = self.proc, None
        if proc:
            try:
                proc.stdin.close()
                proc.wait(timeout=1)
            except (OSError, subprocess.TimeoutExpired):
                proc.kill()  # Only our ordinary child, never Skydive or another user's window.
                proc.wait(timeout=2)
            finally:
                proc.stdout.close()


class Courier:
    """One run or pending question per MCP connection, plus a Windows session-wide lock."""
    def __init__(self, backend=None, now=time.monotonic, sleep=time.sleep):
        self.native = backend or Native()
        self.now, self.sleep = now, sleep
        self.mutex = threading.RLock()
        self.active = self.pending = self.timer = self.bound = None
        self.leased = self.closed = False

    def _release(self):
        if self.timer:
            self.timer.cancel()
        self.pending = self.timer = None
        if self.leased:
            self.leased = False
            try:
                if self.native.request("unlock")["state"] != "released":
                    self.native.close()
            except Exception:
                self.native.close()

    def _expire(self, token):
        with self.mutex:
            if self.pending and self.pending["ticket"] == token:
                self._release()

    def _status(self, desired=None, cancel=None):
        if self.active:
            return {"state": "busy"}
        if self.pending:
            return {"state": "busy", "reason": "awaiting_answer"}
        self.bound = None
        front = self.native.request("front")
        if desired:
            deadline = self.now() + 15
            while front.get("app") != desired.lower():
                if front.get("reason") not in (None, "unsupported_app", "foreground_missing"):
                    return blocked(front["reason"])
                if self.now() >= deadline or cancel.is_set():
                    return blocked("foreground_not_observed")
                self.sleep(0.25)
                front = self.native.request("front")
            # A person switching apps needs time to release the mouse and keys.
            self.sleep(2.05)
            confirmed = self.native.request("front")
            if confirmed != front or cancel.is_set():
                return blocked("target_changed")
        panel = self.native.request("panel")
        state = panel["state"]
        result = {"state": "unavailable", "panel": state,
                  "authorized_session": bool(panel.get("authorized_session"))}
        if front["state"] != "front":
            result["reason"] = front.get("reason", "target_unavailable")
        elif state in READY or state == "needs_consent":
            result.update(state="ready" if state in READY else state,
                          target_id=front["target_id"], app=front["app"])
            self.bound = (front["target_id"], panel["panel_id"], self.now() + 90)
        else:
            result["reason"] = panel.get("reason", state)
        return result

    def call(self, name, args, cancel):
        with self.mutex:
            if self.closed:
                return blocked("closed")
            if name == "deskcourier_stop":
                if self.active:
                    self.active.set()
                    return {"state": "stop_requested", "confirmed": False}
                if self.pending:
                    self._release()
                    return {"state": "released", "reason": "question_abandoned"}
                return blocked("no_owned_task")
            if self.active:
                return {"state": "busy"}
            try:
                if name == "deskcourier_status":
                    return self._status(args.get("wait_for_app"), cancel)
                if name == "deskcourier_release":
                    self._release()
                    self.bound = None
                    return self.native.request("release")
                if name == "deskcourier_run":
                    if self.pending:
                        return {"state": "busy"}
                    if not self.bound or self.bound[0] != args["target_id"] or self.now() > self.bound[2]:
                        return blocked("refresh_status")
                    cfg = dict(target=args["target_id"], panel=self.bound[1],
                               expected=args.get("expected", ""), timeout=args.get("timeout_s", 60))
                    text = args["task"]
                    self.bound = None
                    lease = self.native.request("lock")
                    if lease["state"] != "locked":
                        return lease
                    self.leased = True
                elif name == "deskcourier_reply":
                    saved = self.pending
                    if not saved or not secrets.compare_digest(args["ticket"], saved["ticket"]):
                        return blocked("invalid_ticket")
                    if self.now() >= saved["expires"]:
                        self._release()
                        return blocked("expired")
                    text, cfg = args["answer"], saved["cfg"]
                    self.timer.cancel()
                    self.pending = self.timer = None
                else:
                    return blocked("unknown_method")
            except Exception:
                self._release()
                self.native.close()
                return blocked("transport_unavailable")
            self.active = cancel
        begin = self.now()
        try:
            reply = self._drive(cfg, text, args.get("allow_uac") is True, cancel)
        except Exception:
            self.native.close()
            self.leased = False
            reply = unknown("transport_interrupted")
        finally:
            with self.mutex:
                if cancel.is_set() or not self.pending:
                    self._release()
                self.active = None
                if self.closed:
                    self.native.close()
        reply["elapsed_ms"] = round(1000 * (self.now() - begin))
        return reply

    def _drive(self, cfg, text, consent, cancel):
        ask = self.native.request
        target, pid, expected = cfg["target"], cfg["panel"], cfg["expected"]
        if not clean(text, 480) or (expected and not clean(expected, 120)):
            return blocked("invalid_text")
        def proof():
            return ask("probe", target, field(expected))
        before = proof()
        if before["state"] != "observed":
            return before
        if before.get("matched"):
            return blocked("already_present")
        panel = ask("panel")
        if panel.get("panel_id") != pid:
            return blocked("panel_changed")
        if panel["state"] == "needs_consent":
            if not consent or cancel.is_set():
                return blocked("needs_consent")
            try:
                auth = ask("authorize", target, pid)
            except (OSError, queue.Empty, ValueError):
                # This operation has no task text. A late approval must never submit it.
                self.native.close()
                self.leased = False
                return blocked("authorization_interrupted")
            if auth["state"] != "authorized":
                return auth
            # The secure desktop can consume the last physical input.
            for _ in range(11):
                if cancel.is_set():
                    return blocked("cancelled_before_send")
                self.sleep(0.2)
            panel = ask("panel")
            before = proof()
            if before["state"] != "observed" or before.get("matched"):
                return blocked("recheck_target")
        if panel.get("panel_id") != pid or panel["state"] not in READY:
            return blocked(panel.get("reason", "panel_not_ready"))
        questions = (before.get("question"), panel.get("question"))
        if cfg.get("questions") and cfg["questions"] != questions:
            return blocked("question_changed")
        if not cfg.get("questions") and before.get("question"):
            return blocked("existing_question")
        if cancel.is_set():
            return blocked("cancelled_before_send")
        since = self.now()
        ack = ask("send", target, pid, field(text))
        if ack["state"] != "submitted":
            if ack.get("reason") in {"native_error", "session_lost"}:
                return unknown("submission_uncertain")
            return ack
        submitted = self.now()
        started = quiet = None
        continuous = True
        deadline = submitted + cfg["timeout"]
        while self.now() < deadline:
            panel = ask("panel")
            state = panel["state"]
            if panel.get("panel_id") != pid:
                return unknown("panel_changed")
            if cancel.is_set():
                return self._stop(pid, continuous and started is not None and state == "working")
            if state == "working":
                if quiet is not None:
                    return unknown("activity_resumed")
                if started is None:
                    started = self.now()
                quiet = None
            elif state in READY and started is not None:
                continuous = False
                if quiet is None:
                    quiet = self.now()
                elif self.now() - quiet >= QUIET:
                    result = proof()
                    check = ask("panel")
                    if check.get("panel_id") != pid or check["state"] not in READY:
                        return unknown("panel_unstable")
                    elapsed = {"submit_ms": round(1000 * (submitted-since)),
                               "busy_after_ms": round(1000 * (started-submitted)),
                               "settle_ms": round(1000 * (self.now()-quiet))}
                    if result["state"] != "observed":
                        return {**elapsed, "state": "review_required", "reason": result.get("reason", "target_changed")}
                    latest = (result.get("question"), check.get("question"))
                    q = latest[0] or latest[1]
                    if (q and latest != questions and not all(latest) and not result.get("matched")
                            and clean(q, 180)):
                        return {**elapsed, **self._hold(cfg, latest, cancel)}
                    if expected and result.get("matched") and not q:
                        confirm = proof()
                        if confirm["state"] == "observed" and confirm.get("matched") and not confirm.get("question"):
                            return {**elapsed, "state": "verified", "evidence": "new_visible_label"}
                    return {**elapsed, "state": "review_required", "reason": "no_independent_match"}
            elif state not in READY and not (state == "draft" and self.now()-submitted < 0.7 and started is None):
                return unknown("unconfirmed_panel_state")
            self.sleep(POLL)
        if continuous and started is not None and quiet is None:
            last = ask("panel")
            if last.get("panel_id") == pid and last["state"] == "working":
                return dict(self._stop(pid, True), reason="timeout")
        return unknown("timeout" if started is not None else "no_activity_observed")

    def _hold(self, cfg, questions, cancel):
        with self.mutex:
            if self.closed or cancel.is_set():
                return unknown("cancelled")
            token = secrets.token_hex(16)
            self.pending = dict(ticket=token, cfg=dict(cfg, questions=questions), expires=self.now()+TICKET_LIFETIME)
            self.timer = threading.Timer(TICKET_LIFETIME, self._expire, args=(token,))
            self.timer.daemon = True
            self.timer.start()
            return {"state":"question", "observed_text":questions[0] or questions[1], "trusted":False,
                    "source":"lab" if questions[0] else "skydive_panel",
                    "ticket":token, "expires_in_s":TICKET_LIFETIME}

    def _stop(self, pid, owned):
        result = unknown("cancelled")
        if owned and self.native.request("stop", pid)["state"] == "stop_requested":
            result["state"] = "stop_requested"
            result["confirmed"] = False
            for _ in range(2):
                self.sleep(POLL)
                obs = self.native.request("panel")
                if obs.get("panel_id") != pid or obs["state"] not in READY:
                    return result
            result["confirmed"] = True
        return result

    def close(self):
        with self.mutex:
            self.closed = True
            if self.active:
                self.active.set()
            else:
                self._release()
                self.native.close()
