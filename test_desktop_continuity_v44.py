"""V4.4 desktop regressions through the real offscreen Qt controllers."""
from __future__ import annotations

from datetime import timedelta
import os
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from daily_life import DailyLife
from state import LIFE_FOODS, life_is_hungry
import test_social_integration as fixtures


class DesktopContinuityV44(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SocialIntegration()
        self.fx.setUp()
        self.addCleanup(self.fx.tearDown)
        self.app, self.p, self.s = self.fx.app, self.fx.pet, self.fx.state
        self.rest()

    def rest(self):
        self.fx.rest()
        p = self.p
        p._social._zone_touches.clear()
        p._social._last_touch = -float("inf")
        p._social._mood = None
        p._next_seated_glance = 0.
        p._clear_hover()
        p._return_to_rest()

    def test_mouse_enter_glance_never_eats_a_head_pat(self):
        p = self.p
        pt = QPoint(87, 78)
        for delay in (0, 300, 750):
            with self.subTest(delay=delay):
                self.rest()
                QTest.mouseMove(p, QPoint(2, 1))
                QTest.mouseMove(p, pt)
                self.assertEqual(p._clip_presentation, "pointer_glance")
                self.assertEqual(p._social_context().busy, "idle")
                if delay:
                    QTest.qWait(delay)
                self.assertEqual(p._zone(pt), "pat")
                QTest.mouseClick(p, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pt)
                self.assertEqual(p._social.mood().kind, "pleased")
                self.fx.drain()
        self.rest()
        QTest.mouseMove(p, QPoint(2, 1))
        QTest.mouseMove(p, pt)
        QTest.mousePress(p, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pt)
        QTest.mouseMove(p, pt + QPoint(35, 0))
        QTest.mouseRelease(p, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pt + QPoint(35, 0))
        self.assertIsNone(p._social.mood())
        self.assertIsNone(p._social_touch_capture)

    def test_real_food_receipt_outranks_parallel_job_through_the_last_frame(self):
        p, s = self.p, self.s
        for job in (None, "read", "shop", "garden", "nap"):
            if job:
                self.assertTrue(self.app.life_action("begin_activity", job)["ok"])
                self.fx.drain()
            for food in LIFE_FOODS:
                with self.subTest(job=job, food=food):
                    p._social._zone_touches.clear()
                    p._social._last_touch = -float("inf")
                    s.life["fullness"], s.life["last_ate"], s.life["foods"][food] = 30., 0., 2
                    before_job = s.life["activity"]
                    before_coins = s.life["coins"]
                    before_count = sum(row.count for row in self.fx.entries("food", food))
                    self.assertTrue(self.app.life_action("feed_food", food)["ok"])
                    p._frame_timer.stop()
                    stage = "eat" if food=="cookie" else "episode_eat_"+food+"_hold"
                    while p._clip and p._art.seat_groups.get(p._frame) != stage:
                        p._advance_frame()
                    self.assertTrue(p.is_showing_meal())
                    self.assertEqual(p._hover_text(), "正在吃东西")
                    self.assertEqual(p._social_context().busy, "eat")
                    self.assertEqual(self.app.chat_context()["current_behavior"], "food_eat")
                    sequence = p._clip
                    self.fx.click("tail")
                    self.assertIs(p._clip, sequence)
                    self.assertEqual(p._social_context().busy, "eat")
                    self.assertEqual(s.life["foods"][food], 1)
                    self.assertEqual(s.life["coins"], before_coins)
                    self.assertEqual(s.life["activity"], before_job)
                    self.assertEqual(sum(row.count for row in self.fx.entries("food", food)), before_count + 1)
                    self.fx.drain()
                    self.assertFalse(p.is_showing_meal())
                    self.assertNotEqual(self.app.chat_context().get("current_behavior"), "food_eat")
                    if job:
                        self.assertEqual(p._social_context().busy, job)
            if job:
                self.app.life_action("cancel_activity")
                self.fx.drain()

    def test_auto_meal_when_job_settles_mid_clip_is_not_replaced(self):
        p, s = self.p, self.s
        self.assertTrue(self.app.life_action("begin_activity", "read")["ok"])
        self.fx.drain()
        p._bubble.dismiss()
        p._direct_until = 0.
        s.life["fullness"], s.life["last_ate"] = 30., 0.
        s.life["foods"].update(cookie=0, seed=1, cake=0)
        self.app.tick_life()
        self.assertTrue(p.is_showing_meal())
        before = s.life["coins"]
        s.life["activity"]["ends_at"] = time.time() - 1.
        sequence = p._clip
        self.app.tick_life()
        self.assertEqual(s.life["coins"], before + 2)
        self.assertIsNone(s.life["activity"])
        self.assertIs(p._clip, sequence)
        self.fx.click("pat")
        self.assertIs(p._clip, sequence)
        self.fx.drain()
        self.assertEqual(p._social_context().busy, "idle")
        self.assertEqual(s.life["foods"]["seed"], 0)
        self.assertEqual(sum(row.count for row in self.fx.entries("activity","read")), 1)

    def test_stationary_hover_releases_self_care_but_not_wander(self):
        p, s = self.p, self.s
        self.app.change_setting("life_wander", True)
        s.life.update(fullness=30., last_ate=0., coins=6)
        s.life["foods"].update(cookie=0, seed=0, cake=0)
        self.app.sync_pet_life()
        self.assertTrue(p.can_self_care())
        QTest.mouseMove(p, QPoint(2, 1))
        QTest.mouseMove(p, QPoint(87, 106))
        self.assertIsNotNone(p._hover_point)
        self.assertFalse(p.can_self_care())
        p._hover_timeout()  # tooltip begins, even if its pointer stops moving
        p._hover_moved_at = time.monotonic() - 30.
        self.assertTrue(p._hover_status.isVisible())
        self.assertFalse(p.can_self_care())
        p._hover_timeout()  # tooltip expires without changing pointer position
        self.assertIsNotNone(p._hover_point)
        self.assertTrue(p.can_self_care())
        s.life_tick(online=True, economy_allowed=False)
        self.app.tick_life()
        self.assertLess(s.life["coins"], 6)
        self.assertEqual(sum(s.life["foods"].values()), 1)
        # The broader no-wandering-under-pointer policy is unchanged.
        p._next_caper=0.
        p._user_activity=time.monotonic()-180.
        self.assertFalse(p._wander_eligible(time.monotonic()))

    def test_panel_neutralizes_afterglow_and_does_not_share_ended_toy(self):
        p = self.p
        self.fx.click("pat")
        self.fx.drain()
        self.assertEqual(p._art.seat_groups.get(p._frame), "social_idle_pleased")
        self.app.open_panel("life")
        self.assertIsNone(p._social.mood())
        self.assertEqual(p._art.seat_groups.get(p._frame), "idle")
        self.app.panels["life"].close()
        QTest.qWait(10)
        self.assertFalse(p._scene_blocked)
        self.rest()
        self.assertTrue(p.start_social_play("ball"))
        self.fx.drain()
        self.assertEqual(self.app.chat_context().get("current_toy"), "ball")
        self.app.open_panel("chat")
        self.assertNotIn("current_toy", self.app.chat_context())
        self.assertEqual(self.fx.entries("toy"), [])

    def test_life_memory_names_only_a_completed_toy(self):
        p = self.p
        self.app.change_setting("life_social", False)
        self.fx.click("play")
        self.assertFalse(any(row["kind"] == "play" for row in self.app.daily.recent_memories()))
        self.app.change_setting("life_social", True)
        self.rest()
        self.assertTrue(p.start_social_play("paper_butterfly"))
        self.fx.drain()
        for _ in range(p._social.play.rounds):
            self.fx.click("social_toy")
            self.fx.drain()
        self.assertEqual(sum(row.count for row in self.fx.entries("toy", "paper_butterfly")), 1)
        self.app.open_panel("life")
        label = self.app.panels["life"].daily_memory.text()
        self.assertIn("一起玩了纸蝴蝶", label)
        self.assertNotIn("毛线球", label)
        reopened = DailyLife(self.fx.root / "daily-life.json")
        self.assertTrue(any(row["kind"]=="play" and row["value"]=="paper_butterfly" for row in reopened.recent_memories()))

    def test_default_ambient_line_does_not_invent_sunshine(self):
        s = self.s
        s.life["ambient_due"] = 0.
        with patch("state.random.choice", side_effect=lambda population: population[0]):
            result = s.life_tick(online=True, economy_allowed=False)
        self.assertEqual(result["event"], "ambient")
        self.assertNotIn("晴天", result["text"])
        self.assertIn("发卡", result["text"])

    def test_disabling_routine_suppresses_weight_but_not_learned_state(self):
        p = self.p
        today = self.app.daily.wall()
        self.app.daily.record_social_play("ball", event_id="test:before", at=today-timedelta(days=1))
        self.app.daily.record_social_play("ball", event_id="test:today", at=today)
        weights = self.app.daily.social_weights()
        self.assertGreater(weights["ball"], 1.)
        budget = self.app.daily.social_budget()
        with patch.object(p._social, "tick", return_value=None) as tick:
            p._social_tick(allow_offer=True)
            self.assertEqual(tick.call_args.kwargs["weights"], weights)
            self.app.change_setting("life_routine", False)
            p._social_tick(allow_offer=True)
            self.assertIsNone(tick.call_args.kwargs["weights"])
        self.assertEqual(self.app.daily.social_weights(), weights)
        self.assertEqual(self.app.daily.social_budget(), budget)

    def test_hunger_boundary_and_multiple_panel_visibility(self):
        self.app.open_panel("garden")
        self.app.open_panel("life")
        p = self.p
        garden, life = (self.app.panels[key] for key in ("garden", "life"))
        self.assertTrue(p._scene_blocked)
        for value, hungry in ((52.99, True), (53., True), (53.01, False)):
            self.s.life["fullness"] = value
            self.app.refresh_life()
            self.app.sync_menu()
            expected = "有点饿" if hungry else "刚刚好"
            self.assertIs(life_is_hungry(value), hungry)
            self.assertEqual(life.fullness_text.text(), expected)
            self.assertIn(expected, self.app.status_action.text())
            self.assertEqual(p._life_hungry, hungry)
        garden.close()
        QTest.qWait(10)
        self.assertTrue(p._scene_blocked)
        life.showMinimized()
        QTest.qWait(10)
        self.assertFalse(p._scene_blocked)
        life.showNormal()
        QTest.qWait(10)
        self.assertTrue(p._scene_blocked)
        life.close()
        QTest.qWait(10)
        self.assertFalse(p._scene_blocked)
        self.app.open_panel("garden")
        self.assertTrue(p._scene_blocked)
        garden.close()
        QTest.qWait(10)
        self.assertFalse(p._scene_blocked)
