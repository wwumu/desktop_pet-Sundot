"""V4.2.1 actual Qt arbitration and passive status, isolated saves."""
import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from pathlib import Path
import time
import unittest
from unittest.mock import patch
from PySide6.QtCore import QEvent,QPoint,QPointF,Qt
from PySide6.QtTest import QTest
from desktop_ecology import EpisodePlan
from daily_life import CLIPS
import test_social_integration as fixtures

class DesktopHotfix(unittest.TestCase):
    def setUp(self):
        self.fx=fixtures.SocialIntegration()
        self.fx.setUp()
        self.addCleanup(self.fx.tearDown)
        self.p,self.app,self.s=self.fx.pet,self.fx.app,self.fx.state
        self.fx.rest()
        self.app.change_setting("life_routine",False)
        self.p._social._next_due=float("inf")
        self.p._visitor_due=float("inf")
        self.p._nap_not_before=float("inf")

    def due(self):
        p=self.p
        p._clear_hover()
        p._user_activity=time.monotonic()-90
        p._next_caper=time.monotonic()-1
        p._direct_until=0.;p._settling_until=0.
        p._glance=None

    def idle(self):
        p=self.p
        p._idle_step();p._idle_timer.stop()
        groups=[p._art.seat_groups.get(f,"") for f,_,_ in p._clip]
        legacy={f for name in ("run_l","run_r") for f,_,_ in p._art.clips[name]}
        self.assertFalse(any(f in legacy for f,_,_ in p._clip),"legacy spontaneous run")
        return groups

    def test_idle_default_never_runs_opt_in_authored_walk_and_cooldown(self):
        p=self.p
        self.assertFalse(p._life_wander)
        for _ in range(5):
            self.due()
            self.idle();self.assertFalse(p._wandering);self.fx.drain()
        self.app.change_setting("life_wander",True)
        self.assertGreater(p._next_caper,time.monotonic()+200)
        self.due()
        self.app.change_setting("life_auto",False)
        self.idle();self.assertFalse(p._wandering);self.fx.drain()
        self.app.change_setting("life_auto",True)
        self.due()
        p._life_hungry=True
        self.idle();self.assertFalse(p._wandering);self.fx.drain()
        p._life_hungry=False;p._return_to_rest()
        self.due()
        p._ambient_pending=("wave","",time.monotonic()+5)
        self.assertFalse(p._start_wander())
        self.idle()
        self.assertFalse(p._wandering)
        p._ambient_pending=None
        self.due()
        p._direct_until=time.monotonic()+5
        self.assertFalse(p._start_wander())
        self.idle();self.assertFalse(p._wandering);self.fx.drain()
        self.due()
        p._user_activity=time.monotonic()-5
        self.assertFalse(p._start_wander())
        self.due()
        with patch.dict(p._art.seat_clips,{"episode_walk_left":[]}):
            self.idle();self.assertFalse(p._wandering)
        self.fx.drain()
        self.due()
        anchor=QPoint(p._home_anchor)
        saved=self.s.settings["position"]
        groups=self.idle()
        self.assertTrue(p._wandering)
        self.assertTrue({"episode_stand","episode_sit","episode_walk_left","episode_walk_right"}<=set(groups))
        self.assertGreater(p._next_caper,time.monotonic()+200)
        self.fx.drain()
        self.assertEqual(p.pos(),anchor)
        self.assertEqual(self.s.settings["position"],saved)
        self.idle();self.assertFalse(p._wandering);self.fx.drain()
        self.due()
        self.assertTrue(p._start_wander())
        p._frame_timer.stop()
        for _ in range(p._wander_enter_len+2):p._advance_frame()
        self.assertNotEqual(p.pos(),anchor)
        self.app.change_setting("life_auto",False)
        self.assertFalse(p._wandering)
        self.assertEqual(p.pos(),anchor)

    def test_actual_hover_is_delayed_passive_and_follows_real_job(self):
        p=self.p
        p._life_auto=False
        self.assertTrue(self.app.life_action("begin_activity","read")["ok"])
        self.fx.drain()
        p._bubble.dismiss()
        p._idle_timer.stop()
        p._direct_until=0.;p._settling_until=0.;p._next_seated_glance=0.
        frame=p._frame;job=dict(self.s.life["activity"])
        # A real QTest mouse move is local to this window, never screen lookup.
        pos=self.fx.point("pat")
        QTest.mouseMove(p,pos)
        QTest.qWait(100)
        self.assertFalse(p._hover_status.isVisible())
        QTest.qWait(650)
        self.assertTrue(p._hover_status.isVisible())
        self.assertEqual(p._hover_status._text,"正在读书")
        self.assertEqual(p._frame,frame)
        self.assertFalse(p._clip)
        self.assertEqual(self.s.life["activity"],job)
        flags=p._hover_status.windowFlags()
        self.assertTrue(flags & Qt.WindowType.WindowDoesNotAcceptFocus)
        self.assertTrue(flags & Qt.WindowType.WindowTransparentForInput)
        QTest.mouseMove(p,QPoint(2,2))
        self.assertFalse(p._hover_status.isVisible())
        QTest.mouseMove(p,pos);QTest.qWait(700)
        self.assertTrue(p._hover_status.isVisible())
        p.set_scene_blocked(True)
        self.assertFalse(p._hover_status.isVisible())
        p.set_scene_blocked(False)
        QTest.mouseMove(p,pos+QPoint(1,0));QTest.qWait(700)
        self.assertTrue(p._hover_status.isVisible())
        self.app.toggle_pet()
        self.assertFalse(p._hover_status.isVisible())
        self.assertFalse(p._hover_timer.isActive())

    def test_delayed_remarks_cannot_replace_real_scenes_visitor_or_nap(self):
        p=self.p
        self.due()
        p._ambient_pending=("wave","",time.monotonic()+10)
        self.assertTrue(self.app.life_action("begin_activity","read")["ok"])
        self.fx.drain();p._bubble.dismiss()
        p._ambient_pending=("wave","",time.monotonic()+10)
        before=p._frame
        p._try_ambient()
        self.assertIsNone(p._ambient_pending)
        self.assertEqual(p._frame,before)
        self.assertTrue(self.app.life_action("cancel_activity")["ok"])
        self.fx.drain();self.fx.rest();self.due()
        # Genuine accepted game with actual loaded sprites and waiting pose.
        self.assertTrue(p.start_social_play("ball"));self.fx.drain()
        self.assertEqual(p._social_stage,"play_wait")
        p._ambient_pending=("wave","",time.monotonic()+10)
        token=p._social.play.token
        p._try_ambient()
        self.assertIsNone(p._ambient_pending)
        self.assertEqual(p._social.play.token,token)
        p._visitor_eligible=("bee",);p._visitor_due=time.monotonic()-1
        self.assertFalse(p._visitor_allowed())
        self.assertFalse(p._maybe_visitor(time.monotonic(),90))
        self.assertFalse(p._natural_nap_due(time.monotonic(),500))
        self.fx.rest();self.due()
        p._life_hungry=True
        self.assertFalse(p._natural_nap_due(time.monotonic(),500))
        p._life_hungry=False
        p._ambient_pending=("wave","",time.monotonic()+10)
        self.assertFalse(p._natural_nap_due(time.monotonic(),500))
        p._ambient_pending=None
        # Delayed ordinary talk cannot cut off an actual autonomous read.
        p._life_routine=True
        with patch.object(p._episode_director,"offer",return_value=EpisodePlan("read",(2200,),CLIPS["read"])):
            self.assertTrue(p.consider_episode(self.app.desktop_context(),{"event":"ambient","animation":"read"}))
        clip=list(p._clip)
        p._ambient_pending=("wave","",time.monotonic()+10)
        p._try_ambient()
        self.assertEqual(p._clip,clip)
        self.assertEqual(p._episode_id,"read")
        self.assertIsNone(p._ambient_pending)
        self.fx.drain()

    def test_quiet_nap_receipt_and_manual_drag_keep_true_sleep(self):
        p,app,state=self.p,self.app,self.s
        # A quiet natural nap reaches its end without a wake animation.
        p._rest="sleep";p._nap_until=time.monotonic()-1;p._return_to_rest()
        app.change_setting("quiet",True)
        self.idle()
        self.assertFalse(p.is_sleeping())
        self.assertFalse(p._clip)
        app.change_setting("quiet",False)
        self.fx.rest();self.due()
        # A real automatic meal settled once while the pet panel was blocked.
        state.life["fullness"]=30.;state.life["last_ate"]=0.
        before=state.life["foods"]["seed"]
        receipt=state.feed_food("seed",automatic=True)
        self.assertTrue(receipt["ok"])
        self.assertEqual(state.life["foods"]["seed"],before-1)
        app._record_receipt(receipt)
        app.sync_pet_life()
        p.set_scene_blocked(True)
        p.ambient_react(receipt["animation"],receipt["text"],meaningful=True,receipt=receipt)
        self.assertTrue(p._ambient_events)
        self.assertTrue(app.life_action("begin_activity","nap")["ok"])
        self.fx.drain()
        self.assertTrue(p.is_sleeping())
        job=dict(state.life["activity"]); completed=dict(state.life["completed"])
        p.set_scene_blocked(False);p._bubble.dismiss();p._direct_until=0.
        p._try_ambient()
        self.assertFalse(p._ambient_events)
        self.assertTrue(p.is_sleeping())
        self.assertFalse(p._clip) # the old meal did not impersonate a new nap
        self.assertEqual(state.life["foods"]["seed"],before-1)
        self.assertEqual(sum(r.count for r in self.fx.entries("food","seed")),1)
        self.assertEqual(state.life["activity"],job)
        pos=self.fx.point("play")
        old=QPoint(p.pos())
        QTest.mousePress(p,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,pos)
        QTest.mouseMove(p,pos+QPoint(-30,0))
        self.assertTrue(p._dragging)
        self.assertFalse(p._clip)
        self.assertNotEqual(p.pos(),old)
        QTest.mouseRelease(p,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,pos)
        self.assertFalse(p._dragging)
        self.assertTrue(p.is_sleeping())
        self.assertEqual(p._home_anchor,p.pos())
        self.assertEqual(state.life["activity"],job)
        self.assertEqual(state.life["completed"],completed)
        self.assertFalse(p._clip)
        self.assertEqual(self.fx.entries("activity","nap"),[])
        p._nap_until=time.monotonic()-1
        app.change_setting("quiet",True)
        self.idle()
        self.assertTrue(p.is_sleeping()) # actual scheduled nap still unsettled

    def test_invalid_release_keeps_episode_and_non_drag_route_returns_home(self):
        p,app,state=self.p,self.app,self.s
        self.due();p._life_routine=True
        with patch.object(p._episode_director,"offer",return_value=EpisodePlan("read",(2200,),CLIPS["read"])):
            self.assertTrue(p.consider_episode(app.desktop_context(),{"event":"ambient","animation":"read"}))
        for _ in range(20):
            if p._art.seat_groups.get(p._frame) in ("read","episode_read_hold"):break
            p._frame_timer.stop();p._advance_frame()
        p._frame_timer.stop()
        self.assertIn(p._art.seat_groups.get(p._frame),("read","episode_read_hold"))
        pos=self.fx.point("tail")
        clip=list(p._clip)
        QTest.mousePress(p,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,pos)
        self.assertEqual(p._episode_id,"read")
        QTest.mouseRelease(p,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,QPoint(2,2))
        self.assertEqual(p._episode_id,"read")
        self.assertEqual(p._clip,clip)
        self.assertEqual(self.fx.entries("behavior","read"),[])
        self.fx.drain();self.fx.rest();self.due()
        # Actual flower has grown in this temporary save and the real
        # optional prop route uses the authored stand/walk/flower/sit frames.
        state.life_tick(now=time.time()+150,online=False);app.sync_pet_life()
        self.assertEqual(state.desktop_context()["desk_sunflower_stage"],3)
        app.change_setting("life_wander",True)
        app.change_setting("life_desk_prop",True)
        p._life_routine=True
        home=QPoint(p._home_anchor);saved=state.settings["position"]
        def start_route():
            self.due();p._bubble.dismiss()
            with patch.object(p._episode_director,"offer",return_value=EpisodePlan("garden",(2200,2400),CLIPS["garden"])):
                self.assertTrue(p.consider_episode(app.desktop_context(),{"event":"ambient","animation":"garden"}))
            self.assertTrue(p._scene_positions and p._prop_use_range)
            for _ in range(len(p._clip)):
                p._frame_timer.stop()
                if p.pos()!=home:break
                p._advance_frame()
            self.assertNotEqual(p.pos(),home)
        start_route()
        app.pet.set_scene_blocked(True)
        self.assertEqual(p.pos(),home)
        self.assertIsNone(p._episode_id)
        self.assertEqual(state.settings["position"],saved)
        p.set_scene_blocked(False)
        start_route()
        before_drag=QPoint(p.pos())
        pt=self.fx.point("pat")
        QTest.mousePress(p,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,pt)
        self.assertNotEqual(p.pos(),home)
        QTest.mouseMove(p,pt+QPoint(-20,0))
        self.assertTrue(p._dragging)
        self.assertEqual(p.y(),before_drag.y())
        self.assertFalse(p._clip)
        self.assertIsNone(p._episode_id)
        QTest.mouseRelease(p,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,pt)
        self.assertEqual(p._home_anchor,p.pos())
        self.assertEqual(state.settings["position"],[p.x(),p.y()])

if __name__=="__main__":
    unittest.main()
