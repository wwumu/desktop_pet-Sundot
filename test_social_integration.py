"""Actual V4.2 Qt entry-point tests. Isolated save, no API, no desktop hooks."""
from __future__ import annotations

import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from dataclasses import replace
from datetime import datetime,timedelta
from pathlib import Path
import random
import tempfile
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest

from main import SundotApp
from social_interaction import SocialDirector
from chat_service import public_context


class SocialIntegration(unittest.TestCase):
    def setUp(self):
        self.qt=QApplication.instance() or QApplication([])
        self.qt.setQuitOnLastWindowClosed(False)
        self.temp=tempfile.TemporaryDirectory(prefix="v42-social-isolate-")
        self.root=Path(self.temp.name)/"data_v2"
        self.root.mkdir()
        self.app=SundotApp(self.qt,self.root,use_tray=False)
        self.pet,self.state=self.app.pet,self.app.state
        self.app.life_timer.stop()
        self.pet._idle_timer.stop()
        self.app.first_visit=False

    def tearDown(self):
        self.app.shutdown()
        try:
            self.qt.aboutToQuit.disconnect(self.app.shutdown)
        except (RuntimeError,TypeError):
            pass
        self.qt.processEvents()
        self.temp.cleanup()

    def drain(self):
        """Drive actual Qt frame completion callbacks, no domain-clock shift."""
        for _ in range(150):
            self.pet._frame_timer.stop()
            if not self.pet._clip:
                return
            self.pet._advance_frame()
        self.fail("unexpected repeating clip")

    def rest(self):
        p=self.pet
        p._cancel_social("neutral")
        p.cancel_episode()
        p._cancel_visitor()
        p._bubble.dismiss();p._quick.dismiss()
        p._start_clip([])
        p._rest="sitting";p._glance=None
        p._return_to_rest()
        p._ambient_events.clear();p._ambient_pending=None
        p._ambient_timer.stop()
        p._direct_until=0.;p._settling_until=0.
        p._user_activity=time.monotonic()-25.
        p._visitor_due=float("inf");p._nap_not_before=float("inf")
        self.state.life["fullness"]=90.
        self.app.sync_pet_life()

    def point(self,wanted):
        p=self.pet
        # Actual local Qt alpha hit-test for the frame being displayed.
        rect=p._social_rect().toAlignedRect() if wanted.startswith("social_toy") else p.rect()
        for y in range(rect.top()+1,rect.bottom()):
            for x in range(rect.left()+1,rect.right()):
                if p._zone(QPointF(x,y))==wanted:
                    return QPoint(x,y)
        self.fail(f"{wanted!r} not hittable on real frame {p._frame}")

    def click(self,zone):
        QTest.mouseClick(self.pet,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,self.point(zone))
        self.qt.processEvents()
        self.pet._idle_timer.stop()

    def entries(self,kind=None,item=None,day=None):
        rows=self.app.journal.page(day or self.app.journal.today())
        return [row for row in rows if (kind is None or row.kind==kind) and (item is None or row.item==item)]

    def test_actual_receipts_nap_and_cross_day_journal(self):
        app,p,s=self.app,self.pet,self.state
        self.rest()
        before=s.life["foods"]["seed"];s.life["fullness"]=35.;s.life["last_ate"]=0.
        receipt=app.life_action("feed_food","seed")
        self.assertTrue(receipt["ok"])
        self.assertEqual(s.life["foods"]["seed"],before-1)
        self.assertEqual(sum(r.count for r in self.entries("food","seed")),1)
        app._record_receipt(receipt)
        self.assertEqual(sum(r.count for r in self.entries("food","seed")),1)
        p._frame_timer.stop()
        # A genuine feeding clip is in play, and a valid touch cannot force
        # another receipt or restart this already-settled eating sequence.
        groups=lambda:[p._art.seat_groups.get(f,"") for f,_,_ in p._clip]
        self.assertTrue(any(g.startswith("episode_eat_seed") for g in groups()))
        self.click("pat")
        self.assertEqual(s.life["foods"]["seed"],before-1)
        self.assertTrue(any(g.startswith("episode_eat_seed") for g in groups()))
        self.drain()
        self.rest()
        self.assertTrue(app.life_action("begin_activity","nap")["ok"])
        self.drain()
        self.assertTrue(p.is_sleeping())
        before_job=dict(s.life["activity"]);before_done=s.life["completed"]["nap"]
        # This is a distinct gesture, not a fast repeated click on the food
        # clip: preserve the director's real 650ms touch debounce in tests.
        QTest.qWait(700)
        self.pet._idle_timer.stop()
        self.click("play")
        if len(p._art.seat_clips.get("social_sleep_disturbed",()))>=4:
            self.assertTrue(any(p._art.seat_groups.get(f)=="social_sleep_disturbed" for f,_,_ in p._clip))
        self.assertEqual(s.life["activity"],before_job)
        self.assertEqual(s.life["completed"]["nap"],before_done)
        self.assertTrue(p.is_sleeping())
        self.assertEqual(self.entries("activity","nap"),[])
        self.drain()
        self.assertTrue(app.life_action("cancel_activity")["ok"])
        self.assertIsNone(s.life["activity"])
        self.assertEqual(self.entries("activity","nap"),[])
        self.drain()
        # Actual prior elapsed schedule settles as part of a new explicit
        # job. One journal completion, the actual due date, no reward replay.
        yesterday=(datetime.now()-timedelta(days=1)).replace(hour=20,minute=0,second=0,microsecond=0)
        coins=s.life["coins"]
        with patch("state.time.time",return_value=yesterday.timestamp()):
            self.assertTrue(app.life_action("begin_activity","read")["ok"])
        due=s.life["activity"]["ends_at"]
        result=app.life_action("begin_activity","shop")
        self.assertTrue(result["ok"])
        prior=result["settled_activity"]
        self.assertEqual(prior["completed_at"],due)
        self.assertEqual(s.life["completed"]["read"],1)
        self.assertEqual(s.life["coins"],coins+2)
        day=datetime.fromtimestamp(due).date().isoformat()
        self.assertEqual(sum(r.count for r in self.entries("activity","read",day=day)),1)
        app._record_receipt(result)
        self.assertEqual(sum(r.count for r in self.entries("activity","read",day=day)),1)
        self.assertEqual(s.life["activity"]["id"],"shop")
        self.assertTrue(app.life_action("cancel_activity")["ok"])
        self.assertEqual(self.entries("activity","shop"),[])
        # Journal is its own actual UI, not the chat transcript or DailyLife
        # memory panel. The old archive is still active independently.
        app.open_panel("journal")
        panel=app.panels["journal"]
        self.assertIs(panel.journal,app.journal)
        self.assertTrue(panel.isVisible())
        panel.close()
        self.assertTrue((self.root/"daily-journal.json").exists())
        self.assertNotIn("journal",app.chat_context())
        self.assertEqual(public_context(app.chat_context(),share_state=False,share_weather=False),{})

    def test_real_toy_rounds_and_invitation_outcomes(self):
        app,p,s=self.app,self.pet,self.state
        # Before new art is delivered, incomplete groups must never offer
        # fictional interactions. Final integration acceptance requires both.
        if set(p.social_available())!={"ball","paper_butterfly"}:
            self.skipTest("actual authored toy packs not yet complete")
        self.rest()
        p._social=SocialDirector(available=p.social_available(),rng=random.Random(3),
                                  first_delay=(0,0),interval=(1200,1200),budget=app.daily.social_budget())
        initial=(dict(s.life["foods"]),s.life["coins"],dict(s.life["completed"]),s.settings["position"])
        def offer():
            self.rest()
            p._social._next_due=time.monotonic()-1
            p._idle_step();p._idle_timer.stop()
            self.assertEqual(p._social_stage,"invite_enter")
            self.assertIsNotNone(p._social.invitation)
            self.assertFalse(p._social.invitation.shown)
            self.drain()
            self.assertEqual(p._social_stage,"invite_wait")
            self.assertTrue(p._social.invitation.shown)
            self.assertTrue(p._social_prop_visible)
        offer()
        self.assertEqual(app.daily.social_budget()["shown"],1)
        # Plain head interaction is explicitly NOT accepting an invitation.
        self.click("pat")
        self.assertIsNone(p._social.invitation)
        self.assertIsNone(p._social.play)
        self.assertEqual(self.entries("toy"),[])
        self.drain()
        offer()
        selected=p._social.invitation.toy
        token=p._social.invitation.token
        self.click("social_toy")
        self.assertIsNotNone(p._social.play)
        self.assertEqual(p._social.play.token,token)
        self.assertEqual(p._social.play.completed,0)
        self.drain()
        self.assertEqual(p._social_stage,"play_wait")
        state_ctx=app.chat_context()
        self.assertEqual(state_ctx.get("current_toy"),selected)
        self.assertNotIn("current_toy",public_context(state_ctx,share_state=False,share_weather=False))
        # Invalid toy drag is neither a completed round nor a pet/anchor drag.
        pt=self.point("social_toy")
        QTest.mousePress(p,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,pt)
        QTest.mouseMove(p,pt+QPoint(35,0))
        QTest.mouseRelease(p,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,pt+QPoint(35,0))
        self.assertEqual(p._social.play.completed,0)
        self.assertEqual(s.settings["position"],initial[3])

        def finish_play(toy):
            count=p._social.play.rounds
            self.assertIn(count,(2,3))
            for i in range(count):
                self.assertEqual(p._social_stage,"play_wait")
                self.assertEqual(p._social.play.completed,i)
                self.click("social_toy")
                self.assertEqual(p._social_stage,"round")
                self.assertEqual(p._social.play.completed,i)
                self.assertEqual(len(self.entries("toy",toy)),0)
                self.click("social_toy_moving")
                self.assertEqual(p._social_stage,"round")
                self.assertEqual(p._social.play.completed,i)
                self.drain()
            self.assertIsNone(p._social.play)
            self.assertFalse(p._social_prop_visible)
            self.assertIsNone(p._social_stage)
            self.assertEqual(sum(r.count for r in self.entries("toy",toy)),1)
        finish_play(selected)
        other="paper_butterfly" if selected=="ball" else "ball"
        self.rest()
        # Actual menu action uses the existing Qt signal path; no model or
        # direct pure-policy injection to pretend a session was played.
        app.open_menu(p.pos())
        self.qt.processEvents()
        self.assertTrue(app.toy_options[other].isEnabled())
        app.toy_options[other].trigger()
        QTest.qWait(30)
        p._idle_timer.stop()
        self.assertIsNotNone(p._social.play)
        self.assertEqual(p._social.play.toy,other)
        self.drain()
        app.change_setting("life_invites",False)
        self.assertIsNotNone(p._social.play)   # accepted play not stopped by invite switch
        finish_play(other)
        self.assertEqual(len(self.entries("toy")),2)
        self.assertEqual((s.life["foods"],s.life["coins"],s.life["completed"],s.settings["position"]),initial)

        app.change_setting("life_invites",True)
        offer()
        # Deliberate menu response must survive scene-blocking, and put the
        # real toy away without creating any additional completion.
        app.open_menu(p.pos())
        self.qt.processEvents()
        self.assertIsNotNone(p.social_invite())
        app.invite_options["later"].trigger()
        QTest.qWait(35)
        self.assertIsNone(p._social.invitation)
        self.assertEqual(p._social_stage,"end")
        self.drain()
        self.assertEqual(len(self.entries("toy")),2)

        offer()
        # Toggle only spontaneous invitations off during a shown invitation:
        # neutral removal, no disappointment or missed/earned relation.
        app.change_setting("life_invites",False)
        self.assertIsNone(p._social.invitation)
        self.assertFalse(p._social_prop_visible)
        self.assertEqual(len(self.entries("toy")),2)
        self.rest()
        p._social._next_due=time.monotonic()-1
        p._idle_step()
        self.assertIsNone(p._social.invitation)
        # Explicit chosen game remains possible with invitations off, but
        # quiet/hidden lifecycle always cancels without a false completion.
        app.open_menu(p.pos())
        self.qt.processEvents()
        self.assertTrue(app.toy_options["ball"].isEnabled())
        app.toy_options["ball"].trigger()
        QTest.qWait(30)
        self.drain()
        self.assertIsNotNone(p._social.play)
        app.change_setting("quiet",True)
        self.assertIsNone(p._social.play)
        self.assertFalse(p._social_prop_visible)
        self.assertEqual(len(self.entries("toy")),2)
        self.assertEqual(s.settings["position"],initial[3])
        self.assertLessEqual(p._art.pixmaps.cache_info()["cached"],24)


    def test_real_emotion_decline_timeout_hidden_and_read_resume(self):
        app,p,s=self.app,self.pet,self.state
        if (set(p.social_available())!={"ball","paper_butterfly"} or
                not all(p._art.seat_clips.get(name) for name in
                        ("social_refuse","social_invite_disappointed","social_read_disturbed"))):
            self.skipTest("actual authored social packs not yet complete")
        self.rest()
        p._social=SocialDirector(available=p.social_available(),rng=random.Random(9),
                                  first_delay=(0,0),budget=app.daily.social_budget())
        def offer():
            self.rest();p._social._next_due=time.monotonic()-1
            p._idle_step();p._idle_timer.stop();self.drain()
            self.assertIsNotNone(p.social_invite())
        groups=lambda:[p._art.seat_groups.get(f,"") for f,_,_ in p._clip]
        offer()
        app.open_menu(p.pos());self.qt.processEvents()
        with patch.object(p._social.rng,"random",return_value=0.):
            app.invite_options["decline"].trigger()
            QTest.qWait(35)
        self.assertIsNone(p._social.invitation)
        self.assertEqual(p._social_stage,"end")
        self.assertIn("social_refuse",groups())
        self.drain()
        self.assertEqual(self.entries("toy"),[])

        offer()
        invite=p.social_invite()
        # Force only a controlled deadline in this isolated test, not a fake
        # natural time lapse; the actual idle slot handles the visible timeout.
        p._social._invitation=replace(invite,deadline=time.monotonic()-.01)
        with patch.object(p._social.rng,"random",return_value=0.):
            p._idle_step();p._idle_timer.stop()
        self.assertEqual(p._social_stage,"end")
        self.assertIn("social_invite_disappointed",groups())
        self.assertEqual(p._social.mood().kind,"disappointed")
        self.drain()
        self.assertEqual(self.entries("toy"),[])

        offer()
        app.toggle_pet()
        self.assertFalse(p.isVisible())
        self.assertIsNone(p._social.active)
        self.assertIsNone(p._social.mood())
        self.assertFalse(p._social_prop_visible)
        self.assertEqual(self.entries("toy"),[])
        app.toggle_pet();self.rest()

        # The actual held-book renderer is captured before cancelling the
        # old clip. Only that legitimate read continuation may return.
        from desktop_ecology import EpisodePlan
        from daily_life import CLIPS
        with patch.object(p._episode_director,"offer",return_value=EpisodePlan("read",(2200,),CLIPS["read"])):
            self.assertTrue(p.consider_episode(app.desktop_context(),{"event":"ambient","animation":"read"}))
        for _ in range(24):
            if p._art.seat_groups.get(p._frame) in ("read","episode_read_hold"):
                break
            p._frame_timer.stop();p._advance_frame()
        self.assertIn(p._art.seat_groups.get(p._frame),("read","episode_read_hold"))
        self.click("tail")
        self.assertIn("social_read_disturbed",groups())
        self.assertIsNotNone(p._episode_director._resume)
        self.assertEqual(self.entries("behavior","read"),[])
        self.drain()
        plan,_earliest,_expires=p._episode_director._resume
        self.assertTrue(plan.resumed)
        # Allow the existing director's semantic read resume at its genuine
        # next opportunity, not a new reward or a half-drawn frame.
        p._episode_director._resume=(plan,time.monotonic()-1,time.monotonic()+90)
        p._bubble.dismiss();p._direct_until=0.;p._settling_until=0.
        p._user_activity=time.monotonic()-25.
        self.assertTrue(p.consider_episode(app.desktop_context()))
        self.drain()
        self.assertEqual(sum(row.count for row in self.entries("behavior","read")),1)


if __name__=="__main__":
    unittest.main()
