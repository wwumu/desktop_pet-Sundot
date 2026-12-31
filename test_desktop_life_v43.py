
"""V4.3 desktop-life scenarios through real Qt input/frames, isolated data."""
from __future__ import annotations

import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from dataclasses import replace
from datetime import datetime
import time
import unittest
from unittest.mock import patch
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from desktop_ecology import EpisodePlan
from daily_life import CLIPS
from social_interaction import SocialContext, SocialDirector
import test_social_integration as fixtures


class DesktopLifeV43(unittest.TestCase):
    def setUp(self):
        self.fx=fixtures.SocialIntegration()
        self.fx.setUp()
        self.addCleanup(self.fx.tearDown)
        self.app,self.p,self.s=self.fx.app,self.fx.pet,self.fx.state
        self.fx.rest()
        self.p._social._next_due=float("inf")
        self.p._visitor_due=float("inf")
        self.p._nap_not_before=float("inf")
        self.s.life["ambient_due"]=time.time()+10000

    def groups(self):
        return [self.p._art.seat_groups.get(f,"") for f,_,_ in self.p._clip]

    def advance_to_read(self):
        p=self.p
        for _ in range(120):
            p._frame_timer.stop()
            if (p._art.seat_groups.get(p._frame) in ("read","episode_read_hold")
                    and not (p._clip and p._clip_index<p._read_reply_frames)):
                return
            if not p._clip:
                break
            p._advance_frame()
        self.fail("did not reach a genuine held-book frame")

    def start_walk(self):
        p=self.p
        self.app.change_setting("life_routine",False)
        self.app.change_setting("life_wander",True)
        p._user_activity=time.monotonic()-90.
        p._next_caper=time.monotonic()-1
        p._clear_hover()
        p._glance=None
        self.assertTrue(p._start_wander())
        p._frame_timer.stop()

    def test_walk_is_bounded_walk_stop_walk_stop_with_real_lookup(self):
        p=self.p
        anchor=QPoint(p._home_anchor)
        saved=self.s.settings["position"]
        self.start_walk()
        duration=sum(ms for _,ms,_ in p._clip)
        self.assertTrue(20000<=duration<=40000,duration)
        self.assertEqual(len(p._clip),len(p._scene_positions))
        self.assertEqual(p._scene_positions[-1],anchor)
        self.assertTrue(all(abs(x.x()-anchor.x())<=round(66*p._scale) and x.y()==anchor.y()
                            for x in p._scene_positions))
        self.assertEqual(sum(ms>=4500 for _,ms,_ in p._clip),2)
        look_start,look_end=p._wander_look_range
        self.assertGreater(look_end,look_start)
        self.assertTrue(all(x==p._wander_target for x in p._scene_positions[look_start:look_end]))
        self.assertTrue(any(g in ("episode_walk_observe_left","episode_walk_observe_right") for g in self.groups()))
        next_due=p._next_caper
        self.assertGreater(next_due,time.monotonic()+330.)
        self.fx.drain()
        self.assertEqual(p.pos(),anchor)
        self.assertFalse(p._wandering)
        self.assertIsNone(p._scene_positions)
        self.assertEqual(p._next_caper,next_due)
        self.assertEqual(self.s.settings["position"],saved)

    def test_read_reattaches_original_episode_and_book_is_an_actual_input(self):
        p=self.p
        p._life_bubbles=False
        with patch.object(p._episode_director,"offer",return_value=EpisodePlan("read",(3200,4500),CLIPS["read"])):
            self.assertTrue(p.consider_episode(self.app.desktop_context(),{"event":"ambient","animation":"read"}))
        self.advance_to_read()
        journal=p._episode_journal_id
        plan=p._episode_director._active_plan
        image=p._frame
        before=self.s.life["coins"]
        for reaction in ("read_glance","read_pleased"):
            p._social._last_touch=-float("inf");p._social._zone_touches.clear()
            with patch.object(p._social,"_reaction",return_value=reaction):
                self.fx.click("pat")
            self.assertIn("social_"+reaction,self.groups())
            self.assertEqual(p._episode_journal_id,journal)
            self.assertIs(p._episode_director._active_plan,plan)
            self.assertEqual(self.fx.entries("behavior","read"),[])
            self.advance_to_read()
            self.assertEqual(p._frame,image)
        # The book itself is a different actual local input target. Its
        # response flips a page, no GameState mutation or extra read reward.
        p._social._last_touch=-float("inf");p._social._zone_touches.clear()
        self.fx.click("book")
        self.assertGreater(p._read_reply_frames,0)
        self.assertEqual(p._episode_journal_id,journal)
        self.assertEqual(self.s.life["coins"],before)
        self.fx.drain()
        self.assertEqual(sum(row.count for row in self.fx.entries("behavior","read")),1)
        self.assertEqual(self.s.life["coins"],before)

    def test_paid_read_response_keeps_real_job(self):
        p=self.p
        self.assertTrue(self.app.life_action("begin_activity","read")["ok"])
        self.fx.drain();p._bubble.dismiss()
        job=dict(self.s.life["activity"])
        completed=dict(self.s.life["completed"])
        p._social._last_touch=-float("inf")
        with patch.object(p._social,"_reaction",return_value="read_glance"):
            self.fx.click("pat")
        self.assertIn("social_read_glance",self.groups())
        self.fx.drain()
        self.assertEqual(self.s.life["activity"],job)
        self.assertEqual(self.s.life["completed"],completed)
        self.assertEqual(self.fx.entries("activity","read"),[])
        self.app.change_setting("quiet",True)
        self.assertEqual(self.s.life["activity"],job)

    def test_ball_actually_travels_back_to_new_hittable_position(self):
        p=self.p
        self.assertTrue(p.start_social_play("ball"))
        self.fx.drain()
        old=p._social_toy_wait_center()
        token=p._social.play.token
        self.fx.click("social_toy")
        self.assertEqual(p._social_stage,"round")
        centers=list(p._social_round_centers)
        self.assertEqual(len(centers),len(p._clip))
        self.assertGreater(len(centers),10)
        self.assertNotEqual(centers[-1],old)
        self.assertEqual(centers[-1],p._social_toy_wait_center())
        self.assertGreaterEqual(max(c.x() for c in centers),210.)
        self.assertEqual(p._social.play.completed,0)
        self.fx.click("social_toy_moving")
        self.assertEqual(p._social.play.completed,0)
        self.fx.drain()
        self.assertEqual(p._social_stage,"play_wait")
        self.assertEqual(p._social.play.completed,1)
        self.assertEqual(p._social.play.token,token)
        self.fx.point("social_toy")
        self.assertEqual(self.fx.entries("toy"),[])
        self.app.toggle_pet()
        self.assertFalse(p.social_is_active())
        self.assertEqual(self.fx.entries("toy"),[])

    def test_visible_mood_decays_without_occupying_action_slot(self):
        p=self.p
        p._social._last_touch=-float("inf")
        self.fx.click("pat")
        self.fx.drain()
        mood=p._social.mood()
        self.assertIsNotNone(mood)
        self.assertEqual(mood.kind,"pleased")
        self.assertIsNotNone(p._visible_idle_mood())
        self.assertFalse(p._clip)
        self.assertEqual(p._art.seat_groups.get(p._frame),"social_idle_pleased")
        self.assertIn("心情不错",p._hover_text())
        p._social._mood=replace(mood,started_at=time.monotonic()-20.)
        p._return_to_rest()
        self.assertIsNone(p._visible_idle_mood())
        self.assertEqual(p._art.seat_groups.get(p._frame),"idle")
        p._social._set_mood("annoyed","test_visual",time.monotonic())
        p._return_to_rest()
        self.assertEqual(p._art.seat_groups.get(p._frame),"social_idle_annoyed")
        self.assertFalse(p._clip)
        self.app.change_setting("quiet",True)
        p._return_to_rest()
        self.assertIsNone(p._visible_idle_mood())

    def test_context_line_cooldown_and_priority(self):
        p=self.p
        p._life_bubbles=True
        p._scene_line_due=0.
        p._bubble._last_at=-float("inf")
        p._say_scene_line(("读到一半啦。",),chance=1.)
        self.assertTrue(p._bubble.isVisible())
        p._bubble.dismiss()
        p._say_scene_line(("另一句。",),chance=1.)
        self.assertFalse(p._bubble.isVisible())
        p._scene_line_due=0.;p._bubble._last_at=-float("inf")
        p._say_scene_line(("读到一半啦。",),chance=1.)
        self.assertTrue(p._bubble.isVisible())
        p.ambient_react("feed","真正吃饭",meaningful=True,receipt={"event":"auto_eat","food_id":"seed","receipt_id":"isolated"})
        self.assertFalse(p._bubble._text=="读到一半啦。" and p._bubble.isVisible())
        self.assertTrue(any(g.startswith("episode_eat_seed") for g in self.groups()))
        self.assertLessEqual(p._art.pixmaps.cache_info()["cached"],24)

    def test_frequency_profile_preserves_global_budget_and_rejection_cooldown(self):
        now=[100.]
        d=SocialDirector(clock=lambda:now[0], wall=lambda:datetime(2026,12,31),
                         budget={"day":"2026-12-31","shown":5},day_limit=4,
                         first_delay=(300,480),interval=(900,1800))
        self.assertEqual(d.budget_snapshot()["shown"],5)
        due=d.next_due
        d.configure_pacing("normal")
        self.assertEqual(d.day_limit,6)
        self.assertGreaterEqual(d.next_due,due)
        d.configure_pacing("quiet")
        self.assertEqual(d.day_limit,4)
        self.assertEqual(d.budget_snapshot()["shown"],5)
        self.assertGreaterEqual(d.interval[0],1200.)
        self.assertGreaterEqual(d.next_due,due)

if __name__=="__main__":
    unittest.main()
