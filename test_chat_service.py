"""Offline/unit and loopback mock tests for the optional V4 chat.

Never uses real provider credentials, a live external model, or real game saves.
"""
from __future__ import annotations

import json
import os
import ssl
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from chat_panel import ChatPanel
from chat_service import (
    MAX_RESPONSE_BYTES, ChatConfig, ChatError, ChatResponse, ChatService, IntentGate,
    bounded_history, build_payload, normalize_endpoint, parse_reply,
    public_context, validated_intent, _verified_tls_context, MAX_REPLY_CHARS,
)


def mock_reply(text="喵~", call=None):
    message = {"role": "assistant", "content": text}
    if call is not None:
        message["tool_calls"] = call
    return json.dumps({"choices": [{"message": message}], "usage": {"total_tokens": 55}},
                      ensure_ascii=False).encode("utf-8")


def tool(name, args):
    return [{"id": "untrusted-provider-id", "type": "function",
             "function": {"name": name, "arguments": json.dumps(args)}}]


class ChatRules(unittest.TestCase):
    def test_endpoint_policy(self):
        self.assertEqual(normalize_endpoint("https://api.example.com/v1/"),
                         "https://api.example.com/v1/chat/completions")
        self.assertEqual(normalize_endpoint("http://localhost:8080/v1"),
                         "http://127.0.0.1:8080/v1/chat/completions")
        self.assertEqual(normalize_endpoint("http://[::1]:8080/v1/chat/completions"),
                         "http://[::1]:8080/v1/chat/completions")
        for endpoint in ("http://example.com/v1", "https://name:pass@example.com/v1",
                         "https://example.com/v1?token=123", "https://example.com/v1#x",
                         "file:///tmp/x", "https://examp le.com/v1",
                         "https://example.com/../admin", "https://example.com/x%2fadmin",
                         "http://127.0.0.2:8080/v1", "https://example.com:0/v1"):
            with self.subTest(endpoint=endpoint), self.assertRaises(ChatError):
                normalize_endpoint(endpoint)
        with self.assertRaises(ChatError):
            ChatConfig.from_user("https://example.com/v1", "", "")
        with self.assertRaises(ChatError):
            ChatConfig.from_user("https://example.com/v1", "mock", "bad\nkey")

    def test_payload_private_by_default_and_explicit_context(self):
        raw = {"fullness": 51, "activity": {"id": "garden", "private": "never"},
               "foods": {"cake": 2, "private": 42},
               "weather": {"fresh": True, "condition": "rain", "city": "never-send",
                           "temperature": 17, "coordinates": [1, 2]},
               "diary": "PRIVATE DIARY", "api_key": "PRIVATE KEY"}
        config = ChatConfig.from_user("https://example.com/v1", "fake-model", "fake-secret")
        default = build_payload(config, [], "你好", raw)
        joined = json.dumps(default, ensure_ascii=False)
        self.assertNotIn("PRIVATE", joined)
        self.assertNotIn("饱腹感", joined)
        self.assertNotIn("fake-secret", joined)
        self.assertNotIn("tools", default)
        yes = ChatConfig.from_user("https://example.com/v1", "fake-model", "fake-secret",
                                   share_state=True, share_weather=True, enable_tools=True,
                                   token_field="max_completion_tokens")
        payload = build_payload(yes, [], "你好", raw)
        serialized = json.dumps(payload, ensure_ascii=False)
        for phrase in ("饱腹感", "虚拟零食库存", "用户所选城市新鲜天气", "凉爽"):
            self.assertIn(phrase, serialized)
        self.assertNotIn("never-send", serialized)
        self.assertNotIn("PRIVATE", serialized)
        self.assertIn("tools", payload)
        self.assertEqual(payload["max_completion_tokens"], 512)
        self.assertFalse(payload["stream"])
        self.assertNotIn("fake-secret", repr(config))
        self.assertNotIn("用户所选城市新鲜天气",
                         public_context({"weather": {"fresh": False, "condition": "rain"}},
                                        share_state=False, share_weather=True))
        with self.assertRaises(ChatError):
            build_payload(yes, [], "我的密钥 fake-secret", raw)

    def test_tls_defaults_and_secret_redaction(self):
        ctx = _verified_tls_context()
        self.assertTrue(ctx.check_hostname)
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
        self.assertIsNone(ctx.keylog_filename)
        # An echoed key which crosses the output limit must not leave a partial
        # copy in transcript or later request history.
        reply = parse_reply(mock_reply("x"*(MAX_REPLY_CHARS-3)+"fake-secret"),
                            secret="fake-secret")
        self.assertNotIn("fak", reply.text)
        config = ChatConfig.from_user("https://example.com/v1", "mock", "fake-secret")
        with self.assertRaises(ChatError):
            build_payload(config, [{"role":"user", "content":"fake-secret"},
                                   {"role":"assistant", "content":"a"}], "hello")

    def test_history_only_complete_pairs_and_bounds(self):
        items = []
        for _ in range(25):
            items.extend([{"role": "user", "content": "u" * 1000},
                          {"role": "assistant", "content": "a" * 2000}])
        items.append({"role": "system", "content": "private system injection"})
        hist = bounded_history(items)
        self.assertTrue(hist)
        self.assertLessEqual(len(hist), 12)
        self.assertLessEqual(sum(len(x["content"]) for x in hist), 6200)
        self.assertEqual([x["role"] for x in hist], ["user", "assistant"] * (len(hist)//2))

    def test_response_invalid_tools_and_only_one_confirmed_operation(self):
        disabled = parse_reply(mock_reply("想吃", tool("feed_food", {"food_id": "cake"})), enable_tools=False)
        self.assertIsNone(disabled.intent)
        self.assertTrue(disabled.rejected_tools)
        invalid = [
            tool("open_file", {"path": "C:/private"}),
            tool("feed_food", {"food_id": "cookie", "command": "run"}),
            tool("begin_activity", {"activity_id": "shell"}),
            tool("express", {"mood": "happy"}) + tool("cancel_activity", {}),
            tool("feed_food", {"food_id": 12}),
        ]
        for call in invalid:
            with self.subTest(call=call):
                reply = parse_reply(mock_reply("喵", call), enable_tools=True)
                self.assertIsNone(reply.intent)
                self.assertTrue(reply.rejected_tools)
        result = parse_reply(mock_reply(None, tool("feed_food", {"food_id": "cake"})), enable_tools=True)
        self.assertEqual(result.intent.action, "feed_food")
        gate = IntentGate()
        proposal = gate.propose("same-request", result.intent)
        calls = []
        def handler(a, args):
            calls.append((a, args))
            return {"ok": True, "text": "已按游戏规则操作"}
        self.assertEqual(calls, [])
        self.assertFalse(gate.confirm("untrusted-provider-id", handler)["ok"])
        self.assertTrue(gate.confirm(proposal.operation_id, handler)["ok"])
        self.assertFalse(gate.confirm(proposal.operation_id, handler)["ok"])
        self.assertIsNone(gate.propose("same-request", result.intent))
        self.assertEqual(calls, [("feed_food", {"food_id": "cake"})])
        p2 = gate.propose("another", result.intent)
        gate.discard()
        self.assertFalse(gate.confirm(p2.operation_id, handler)["ok"])
        self.assertEqual(len(calls), 1)


class _FakeHTTPHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        # Mock never prints request bodies or Authorization.
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(n)
        self.server.requests.append((self.path, json.loads(raw), self.headers.get("Authorization")))
        if self.path.startswith("/wait"):
            time.sleep(.5)
        if self.path.startswith("/redirect"):
            self.send_response(307)
            self.send_header("Location", "/unexpected/chat/completions")
            self.end_headers()
            return
        if self.path.startswith("/big"):
            raw = b"a" * (MAX_RESPONSE_BYTES + 10)
        elif self.path.startswith("/tool"):
            raw = mock_reply("想吃一份蛋糕。", tool("feed_food", {"food_id": "cake"}))
        elif self.path.startswith("/bad"):
            raw = b"<html>bad</html>"
        elif self.path.startswith("/echo"):
            raw = mock_reply("fake-secret")
        else:
            raw = mock_reply("今天也一起发呆吧。")
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass


def wait_until(predicate, timeout_ms=1800):
    if predicate():
        return True
    loop = QEventLoop()
    poll = QTimer()
    poll.setInterval(12)
    poll.timeout.connect(lambda: loop.quit() if predicate() else None)
    timeout = QTimer()
    timeout.setSingleShot(True)
    timeout.timeout.connect(loop.quit)
    timeout.start(timeout_ms)
    poll.start()
    loop.exec()
    poll.stop()
    timeout.stop()
    return bool(predicate())


class MockQtChat(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt_app = QApplication.instance() or QApplication([])
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _FakeHTTPHandler)
        cls.httpd.daemon_threads = True
        cls.httpd.requests = []
        cls.server_thread = threading.Thread(target=cls.httpd.serve_forever,
                                             kwargs={"poll_interval": .03}, daemon=True)
        cls.server_thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.server_thread.join(.8)

    def config(self, path, **kw):
        return ChatConfig.from_user(
            f"http://127.0.0.1:{self.httpd.server_port}/{path}/v1",
            "local-mock", "fake-secret", **kw,
        )

    def run_request(self, path, *, timeout_ms=1500, cancel=False):
        service = ChatService(hard_timeout_ms=timeout_ms)
        results = []
        service.succeeded.connect(lambda i, r: results.append(("success", i, r)))
        service.failed.connect(lambda i, e: results.append(("failure", i, e)))
        rid = service.send(self.config(path), [], "你好")
        if cancel:
            service.cancel()
        self.assertTrue(wait_until(lambda: bool(results), timeout_ms + 800))
        self.assertFalse(service.busy)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0][1], rid)
        return results[0]

    def test_async_roundtrip_redirect_malformed_and_bounded(self):
        count = len(self.httpd.requests)
        ok = self.run_request("normal")
        self.assertEqual(ok[0], "success")
        self.assertEqual(ok[2].text, "今天也一起发呆吧。")
        path, payload, auth = self.httpd.requests[-1]
        self.assertEqual(auth, "Bearer fake-secret")
        self.assertNotIn("fake-secret", json.dumps(payload))
        self.assertEqual(len(self.httpd.requests), count + 1)
        before = len(self.httpd.requests)
        redirect = self.run_request("redirect")
        self.assertEqual(redirect[0], "failure")
        self.assertEqual(len(self.httpd.requests), before + 1)
        self.assertIn("重定向", redirect[2])
        self.assertEqual(self.run_request("bad")[0], "failure")
        self.assertEqual(self.run_request("big")[0], "failure")
        self.assertNotIn("fake-secret", self.run_request("echo")[2].text)

    def test_timeout_and_cancel(self):
        cancelled = self.run_request("wait", cancel=True)
        self.assertEqual(cancelled[0], "failure")
        self.assertIn("取消", cancelled[2])
        expired = self.run_request("wait", timeout_ms=100)
        self.assertEqual(expired[0], "failure")
        self.assertIn("超时", expired[2])

    def test_cancel_late_result_never_replayed(self):
        service = ChatService(hard_timeout_ms=1500)
        notified = []
        service.succeeded.connect(lambda i, result: notified.append(("success", i)))
        service.failed.connect(lambda i, msg: notified.append(("failure", i)))
        count = len(self.httpd.requests)
        rid = service.send(self.config("wait"), [], "hello")
        self.assertTrue(wait_until(lambda: len(self.httpd.requests) == count+1))
        service.cancel()
        self.assertEqual(notified, [("failure", rid)])
        self.assertTrue(wait_until(lambda: service._worker is None))
        next_id = service.send(self.config("normal"), [], "hello")
        self.assertTrue(wait_until(lambda: len(notified) == 2))
        self.assertEqual(notified, [("failure", rid), ("success", next_id)])
        self.assertEqual(len(self.httpd.requests), count+2)

    def test_real_dialog_entrypoint_default_no_api_and_confirm_once(self):
        actions = []
        reads = []
        def ctx():
            reads.append(1)
            return {"fullness": 50, "foods": {"cake": 2}, "activity": None}
        def action(name, args):
            actions.append((name, args))
            return {"ok": True, "text": "已完成模拟投喂"}
        panel = ChatPanel(ctx, action, minimum_send_gap=0.)
        self.addCleanup(panel.shutdown)
        panel.show()
        self.qt_app.processEvents()
        before = len(self.httpd.requests)
        panel.input.setText("早上好")
        panel.send_current()
        self.assertFalse(panel.active)
        self.assertFalse(panel.share_weather.isChecked())
        self.assertIn("冷热与风况", panel.share_weather.text())
        self.assertEqual(len(self.httpd.requests), before)
        panel.endpoint.setText(self.config("tool").endpoint)
        panel.model.setText("local-mock")
        panel.key.setText("fake-secret")
        panel.allow_actions.setChecked(True)
        panel.enable_connection()
        panel.input.setText("可以喂小蛋糕吗？")
        panel.send_button.click()
        self.assertTrue(wait_until(lambda: panel.proposal_card.isVisible()))
        self.assertEqual(len(reads), 0)
        self.assertEqual(len(actions), 0)
        self.assertEqual(len(self.httpd.requests), before + 1)
        panel.approve_button.click()
        panel.approve_button.click()
        self.assertEqual(actions, [("feed_food", {"food_id": "cake"})])
        self.assertEqual(len(self.httpd.requests), before + 1)
        panel.input.setText("再吃一个？")
        panel.send_button.click()
        self.assertTrue(wait_until(lambda: panel.proposal_card.isVisible()))
        panel.hide()
        panel.confirm_action()
        self.assertEqual(len(actions), 1)
        panel.disable_connection()
        self.assertFalse(panel.active)
        self.assertEqual(panel.transcript.toPlainText(), "")
        self.assertEqual(panel.key.text(), "")


if __name__ == "__main__":
    unittest.main()
