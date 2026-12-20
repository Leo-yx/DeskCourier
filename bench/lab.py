"""Single-run course note exercise. No third-party packages, scripts or disk logs."""

import argparse
import json
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl


QUESTION = "DC_QUESTION: 这份笔记归入哪个小组？请选择 A、B 或 C。"
COURSES = ("光谱学", "信号处理", "数值计算")
KINDS = ("课堂笔记", "复习提纲", "实验记录")
GROUPS = ("A", "B", "C")
CSS = Path(__file__).with_name("lab.css").read_text(encoding="utf-8")


def choices(name, title, items):
    buttons = "".join(
        f'<label><input required type="radio" name="{name}" value="{i}">{item}</label>'
        for i, item in enumerate(items)
    )
    return f"<fieldset><legend>{title}</legend><div>{buttons}</div></fieldset>"


class Exercise:
    def __init__(self, mode, runner):
        self.mode, self.runner = mode, runner
        self.answer = secrets.choice(GROUPS) if mode == "question" else None
        self.expected = "DC_DONE " + secrets.token_hex(6).upper()
        self.path = "/" + secrets.token_urlsafe(24)
        self.ticket = secrets.token_hex(16)
        self.stage = "start"
        self.attempts = 0
        self.started = self.asked = self.ended = None

    def task(self):
        start = "只操作当前 DeskCourier Lab 网页。点击“开始整理”，选择“信号处理”和“实验记录”，"
        tail = "点击“确认归档”，看到结果后停止。"
        if self.answer:
            start += ("点击“下一步”。看到 DC_QUESTION 时停在该页，等 Codex 读取问题。"
                      "禁止猜测或切换窗口。收到原通道答复后，再选择对应小组，")
        return start + tail

    def submit(self, fields):
        """Validate a fresh form and advance exactly one step, under the server lock."""
        if self.ended is not None or fields.pop("ticket", None) != self.ticket:
            return 409
        if self.stage == "start" and not fields:
            self.started = time.monotonic()
            self.stage = "sort"
        elif (self.stage == "sort" and set(fields) == {"course", "kind"}
              and all(v in ("0", "1", "2") for v in fields.values())):
            self.attempts += 1
            if (fields["course"], fields["kind"]) == ("1", "2"):
                if self.answer:
                    self.stage = "question"
                    self.asked = time.monotonic()
                else:
                    self.stage = "verified"
                    self.ended = time.monotonic()
        elif (self.stage == "question" and set(fields) == {"group"}
              and fields["group"] in ("0", "1", "2")):
            correct = GROUPS[int(fields["group"])] == self.answer
            self.stage = "verified" if correct else "wrong_group"
            self.ended = time.monotonic()
        else:
            return 400
        self.ticket = secrets.token_hex(16)
        return 200

    def result(self, interventions):
        end = self.ended if self.ended is not None else time.monotonic()
        return {
            "mode": self.mode, "runner": self.runner,
            "outcome": self.stage if self.ended is not None else "interrupted",
            "elapsed_ms": None if self.started is None else round((end - self.started) * 1000),
            "question_ms": None if self.asked is None else round((end - self.asked) * 1000),
            "attempts": self.attempts, "interventions": interventions,
        }

    def page(self):
        action = "确认归档"
        if self.stage == "start":
            body = "<h2>整理一份课程笔记</h2><p>选择课程和资料类型。"
            if self.answer:
                body += "分组信息需要向 Codex 询问。"
            body += "点击下方按钮开始计时。</p>"
            action = "开始整理"
        elif self.stage == "sort":
            body = '<p role="alert">分类有误，请核对课程与资料类型。</p>' if self.attempts else ""
            body += choices("course", "课程", COURSES) + choices("kind", "资料类型", KINDS)
            if self.answer:
                action = "下一步"
        elif self.stage == "question":
            body = (f'<p class="signal">{QUESTION}</p>'
                    "<p>收到 Codex 回复后再选择。小组只能提交一次。</p>"
                    + choices("group", "归档小组", GROUPS))
        elif self.stage == "verified":
            body = f'<h2>笔记已归档</h2><p class="signal">{self.expected}</p>'
        else:
            body = '<h2>小组不匹配</h2><p role="alert">本轮已结束，笔记未归档。</p>'
        if self.ended is None:
            body = (f'<form method="post" action="{self.path}" autocomplete="off">'
                    f'<input type="hidden" name="ticket" value="{self.ticket}">'
                    f'{body}<button type="submit">{action}</button></form>')
        return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>DeskCourier Lab</title><style>{CSS}</style></head>
<body><main>
<header><span>DeskCourier Lab</span><span>课程档案室</span></header>
<article>
<section><div><small>课程笔记</small><h1>采样与混叠</h1>
<p>信号处理课的实验记录</p></div>
<svg viewBox="0 0 208 88" aria-hidden="true" fill="none" stroke="currentColor">
<path opacity=".42" d="M0 44H208M24 4V84M64 4V84M104 4V84M144 4V84M184 4V84"/>
<path stroke-width="3" d="M0 44Q10 4 20 44T40 44T60 44T80 44T100 44T120 44T140 44T160 44T180 44T200 44"/>
<path stroke-dasharray="4 4" d="M0 44Q50 4 100 44T200 44"/>
</svg></section>
<div class="work">{body}</div>
</article></main></body></html>""".encode("utf-8")


class LabServer(ThreadingHTTPServer):
    def __init__(self, exercise):
        self.exercise = exercise
        self.lock = threading.Lock()
        self.finished = threading.Event()
        super().__init__(("127.0.0.1", 0), Handler)
        self.host = f"127.0.0.1:{self.server_port}"
        self.origin = "http://" + self.host
        self.timeout = 0.25

    def handle_error(self, request, client_address):
        # Keep network errors free of request data.
        pass


class Handler(BaseHTTPRequestHandler):
    timeout = 4

    def log_message(self, *args):
        pass

    def reply(self, status, data=b""):
        self.send_response(status)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; style-src 'unsafe-inline'; "
                         "form-action 'self'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)

    def allowed(self):
        return (self.headers.get_all("Host") == [self.server.host]
                and self.path == self.server.exercise.path)

    def do_GET(self):
        if not self.allowed():
            return self.reply(404)
        with self.server.lock:
            page = self.server.exercise.page()
        self.reply(200, page)

    def do_POST(self):
        if "Transfer-Encoding" in self.headers:
            return self.reply(415)
        try:
            length, = self.headers.get_all("Content-Length", [])
            size = int(length)
            # Read a bounded body before closing a rejected loopback connection.
            # Unread POST bytes may cause an RST on Windows before the error is seen.
            if not 1 <= size <= 4096:
                raise ValueError
            data = self.rfile.read(size)
            if not self.allowed():
                return self.reply(404)
            if self.headers.get_all("Origin") != [self.server.origin]:
                return self.reply(403)
            if self.headers.get_content_type() != "application/x-www-form-urlencoded":
                return self.reply(415)
            if size > 256:
                raise ValueError
            pairs = parse_qsl(data.decode("ascii"), strict_parsing=True,
                              keep_blank_values=True, max_num_fields=3)
            if len(data) != size or len(dict(pairs)) != len(pairs):
                raise ValueError
        except ValueError:
            return self.reply(400)
        ex = self.server.exercise
        with self.server.lock:
            status = ex.submit(dict(pairs))
            page = ex.page() if status in (200, 409) else b""
            done = status == 200 and ex.ended is not None
        try:
            self.reply(status, page)
        finally:
            if done:
                self.server.finished.set()


def intervention_count():
    while True:
        try:
            text = input("额外人工干预次数（不含规定问答，回车表示未填）> ").strip()
        except (EOFError, KeyboardInterrupt):
            return None
        if not text:
            return None
        if text.isdecimal() and len(text) <= 9:
            return int(text)


def main():
    parser = argparse.ArgumentParser(description="DeskCourier 单轮离线验收")
    parser.add_argument("--mode", required=True, choices=("basic", "question"))
    parser.add_argument("--runner", required=True, choices=("computer-use", "skydive", "deskcourier"))
    parser.add_argument("--no-prompt", action="store_true", help="不询问干预次数，记录为 null")
    args = parser.parse_args()
    ex = Exercise(args.mode, args.runner)
    with LabServer(ex) as server:
        print("URL=" + server.origin + ex.path)
        print("TASK=" + ex.task())
        print("EXPECTED=" + ex.expected)
        if ex.answer:
            print("ANSWER=" + ex.answer)
        print("仅供 Codex 核对。操作前请隐藏终端。Ctrl+C 可结束本轮。", flush=True)
        try:
            while not server.finished.is_set():
                server.handle_request()
        except KeyboardInterrupt:
            pass
        with server.lock:
            result = ex.result(None)
    if not args.no_prompt:
        result["interventions"] = intervention_count()
    print("DC_RESULT " + json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
