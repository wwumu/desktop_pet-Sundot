"""V4.4 regressions for lifetime, privacy, and exact hit geometry."""
from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QTimer
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu

from chat_panel import ChatPanel
from chat_service import ChatResponse, build_payload, validated_intent
from garden import GardenWindow
from garden_workshop import BlueprintDialog
from main import SundotApp
from pet import _FrameHitMask
from state import GameState
from weather_service import ThreadWeatherTransport, search_url


class StabilityRegressions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])
        cls.qt.setQuitOnLastWindowClosed(False)

    def flush(self):
        self.qt.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.qt.processEvents()

    def test_ephemeral_garden_objects_release_after_native_exec(self):
        with tempfile.TemporaryDirectory() as tmp:
            window = GardenWindow(GameState(Path(tmp) / "state.json"), lambda *_: None, lambda *_: None)
            window.show()
            workshop = window.workshop
            self.assertIsNotNone(workshop)
            self.flush()

            def dismiss_and_check(open_now, typ):
                seen = []
                def dismiss():
                    for popup in window.findChildren(typ):
                        if popup.isVisible():
                            seen.append(True)
                            popup.close()
                baseline = len(window.findChildren(typ))
                for _ in range(12):
                    QTimer.singleShot(0, dismiss)
                    open_now()
                    self.flush()
                    self.assertEqual(len(window.findChildren(typ)), baseline)
                self.assertEqual(len(seen), 12)

            try:
                dismiss_and_check(window._seed_menu, QMenu)
                dismiss_and_check(lambda: window._decor_menu(0), QMenu)
                window.show_workshop()
                self.flush()
                dismiss_and_check(lambda: workshop._menu(6, QPoint(200, 200)), QMenu)
                dismiss_and_check(workshop._color, QMenu)
                dismiss_and_check(workshop._plans, BlueprintDialog)
            finally:
                window.close()
                window.deleteLater()
                self.flush()

    def test_failed_weather_thread_start_does_not_consume_capacity(self):
        transport = ThreadWeatherTransport()
        received = []
        url = search_url("Fake City")
        with patch("weather_service.threading.Thread.start", side_effect=RuntimeError):
            for _ in range(3):
                transport.get(url, lambda *reply: received.append(reply))
            cancel = transport.get(url, lambda *reply: received.append(("cancelled", reply)))
            cancel()
            self.assertEqual(received, [])
            self.assertEqual(transport._workers, set())
            self.assertEqual(transport._pending, {})
            self.flush()
            self.assertEqual(received, [(None, "worker_start")] * 3)
        with patch("weather_service._http_json", return_value=({"ok": True}, None)):
            transport.get(url, lambda *reply: received.append(reply))
            for _ in range(100):
                if len(received) == 4:
                    break
                QTest.qWait(10)
        self.assertEqual(received[-1], ({"ok": True}, None))
        self.assertFalse(transport._workers or transport._pending)

    def test_chat_endpoint_change_drops_share_and_tool_grants(self):
        panel = ChatPanel(action_handler=lambda *_: None)
        self.addCleanup(panel.shutdown)
        options = panel.share_state, panel.share_weather, panel.allow_actions
        panel.endpoint.setText("https://same.invalid/v1")
        panel.model.setText("mock")
        for option in options:
            option.setChecked(True)
        panel.enable_connection()
        self.assertTrue(panel._config.share_state and panel._config.share_weather and panel._config.enable_tools)
        panel.disable_connection()
        panel.endpoint.setText("https://same.invalid/v1/chat/completions")
        self.assertTrue(all(option.isChecked() for option in options))
        panel.endpoint.setText("https://same.invalid/v2")
        self.assertFalse(any(option.isChecked() for option in options))
        panel.enable_connection()
        config = panel._config
        self.assertFalse(config.share_state or config.share_weather or config.enable_tools)
        outbound = build_payload(config, [], "hello", {
            "fullness": 41, "weather": {"fresh": True, "condition": "rain"},
        })
        unshared = build_payload(config, [], "hello")
        self.assertEqual(outbound, unshared)
        self.assertNotIn("tools", outbound)

    def test_cancel_proposal_cannot_switch_tasks_or_report_natural_completion_as_cancel(self):
        with tempfile.TemporaryDirectory() as tmp:
            controller = SundotApp(self.qt, Path(tmp), use_tray=False)
            try:
                controller.life_timer.stop()
                controller.open_panel("chat")
                panel = controller.panels["chat"]
                panel.endpoint.setText("https://mock.invalid")
                panel.model.setText("mock-model")
                panel.allow_actions.setChecked(True)
                panel.enable_connection()
                panel._min_gap = 0
                self.flush()
                state = controller.state
                now = time.time()
                intent = validated_intent("cancel_activity", {})

                def propose(rid, before_reply=lambda: None):
                    panel.input.setText("取消这项活动")
                    with patch.object(panel._service, "send", return_value=rid) as send:
                        panel.send_current()
                    info = send.call_args
                    self.assertNotIn("receipt_id", str(info))
                    before_reply()
                    panel._reply(rid, ChatResponse("等你确认", intent))
                    self.assertIsNotNone(panel._gate.pending)

                self.assertTrue(state.begin_activity("read", now=now)["ok"])
                expected_new = lambda: state.begin_activity("shop", now=now+2)
                def replace_task():
                    self.assertTrue(state.cancel_activity(now=now+1)["ok"])
                    self.assertTrue(expected_new()["ok"])
                propose("stale", replace_task)
                panel.confirm_action()
                self.assertEqual(state.life["activity"]["id"], "shop")
                self.assertIsNone(panel._last_confirmed_action)
                self.assertIn("没有取消其他活动", panel.transcript.toPlainText())

                propose("valid")
                with patch("state.time.time", return_value=now+3):
                    panel.confirm_action()
                self.assertIsNone(state.life["activity"])
                self.assertEqual(panel._last_confirmed_action["action"], "cancel_activity")
                panel._last_confirmed_action = None

                self.assertTrue(state.begin_activity("read", now=now+10)["ok"])
                propose("elapsed")
                balance = state.life["coins"]
                finish = state.life["activity"]["ends_at"]+1
                with patch("state.time.time", return_value=finish):
                    panel.confirm_action()
                    panel.confirm_action()
                self.assertIsNone(state.life["activity"])
                self.assertEqual(state.life["coins"], balance+2)
                self.assertIsNone(panel._last_confirmed_action)
                self.assertIn("这项安排没有被取消", panel.transcript.toPlainText())
            finally:
                controller.shutdown()
                self.qt.aboutToQuit.disconnect(controller.shutdown)
                self.flush()

    def test_one_bit_masks_match_alpha_threshold_and_odd_row_stride(self):
        for fmt in (QImage.Format.Format_RGBA8888, QImage.Format.Format_RGB32, QImage.Format.Format_Alpha8):
            for w, h in ((1, 1), (3, 3), (13, 7), (480, 12)):
                with self.subTest(format=fmt, shape=(w,h)):
                    image = QImage(w,h,fmt)
                    levels = (0,1,23,24,25,31,127,128,254,255)
                    for y in range(h):
                        for x in range(w):
                            image.setPixelColor(x,y,QColor(39,59,79,levels[(x+7*y)%len(levels)]))
                    alpha = image.convertToFormat(QImage.Format.Format_Alpha8)
                    mask = _FrameHitMask(image)
                    self.assertEqual(mask.size(), image.size())
                    self.assertEqual(mask.rect(), image.rect())
                    self.assertLessEqual(mask.sizeInBytes()*8-7, alpha.sizeInBytes())
                    for y in range(h):
                        for x in range(w):
                            self.assertEqual(mask.hit(x,y), alpha.pixelColor(x,y).alpha() >= 24)
