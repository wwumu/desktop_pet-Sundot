"""Pure social state machine tests. Synthetic clock and no player files."""
from dataclasses import replace
from datetime import datetime,timedelta
import random
import unittest
from social_interaction import SocialDirector, SocialContext, EMOTIONS

class Clock:
    def __init__(self):
        self.now=100.
        self.day=datetime(2026,12,30,12)
    def monotonic(self):return self.now
    def wall(self):return self.day
    def step(self,seconds):self.now+=seconds;self.day+=timedelta(seconds=seconds)

IDLE=SocialContext()
SOCIAL=SocialContext(busy="social",stage="invite_wait")

class SocialTests(unittest.TestCase):
    def setUp(self):
        self.clock=Clock()
        self.make()
    def make(self,**kw):
        args=dict(clock=self.clock.monotonic,wall=self.clock.wall,rng=random.Random(7),
                  first_delay=(0,0),available=("ball","paper_butterfly"))
        args.update(kw)
        self.d=SocialDirector(**args)
    def show(self):
        event=self.d.tick(IDLE)
        self.assertEqual(event.kind,"invite")
        self.assertFalse(self.d.invitation.shown)
        self.assertTrue(self.d.confirm_shown(event.token,SOCIAL))
        self.assertTrue(self.d.invitation.shown)
        return event.token
    def accept(self):
        token=self.show()
        event=self.d.respond(token,"accept",SOCIAL)
        self.assertEqual(event.kind,"accepted")
        return token

    def test_provisional_display_and_actual_wait_range(self):
        event=self.d.tick(IDLE)
        self.assertEqual(self.d.budget_snapshot()["shown"],0)
        self.assertIsNone(self.d.respond(event.token,"accept",SOCIAL))
        self.assertTrue(self.d.confirm_shown(event.token,SOCIAL))
        self.assertFalse(self.d.confirm_shown(event.token,SOCIAL))
        inv=self.d.invitation
        self.assertTrue(15<=inv.deadline-inv.started_at<=25)
        self.assertEqual(self.d.budget_snapshot()["shown"],1)
        self.assertIsNone(self.d.tick(SOCIAL))
        self.assertIsNone(self.d.respond("old","accept",SOCIAL))
        self.assertEqual(self.d.respond(event.token,"later",SOCIAL).kind,"later")
        self.assertIsNone(self.d.active)
        self.assertIsNone(self.d.respond(event.token,"accept",SOCIAL))
        self.assertGreaterEqual(self.d.next_due-self.clock.now,1200)

    def test_renderer_failure_does_not_count_or_emote(self):
        e=self.d.tick(IDLE)
        self.clock.step(4)
        result=self.d.tick(SOCIAL)
        self.assertEqual(result.kind,"cancelled")
        self.assertEqual(result.reason,"invite_not_shown")
        self.assertEqual(self.d.budget_snapshot()["shown"],0)
        self.assertIsNone(self.d.mood())
        self.assertFalse(self.d.confirm_shown(e.token,SOCIAL))
        self.assertIsNone(self.d.tick(IDLE,available=()))

    def test_accepted_completion_exactly_once_and_cooldown(self):
        token=self.accept()
        total=self.d.play.rounds
        self.assertIn(total,(2,3))
        self.assertIsNone(self.d.respond(token,"accept",SOCIAL))
        self.assertIsNone(self.d.round_completed(token,2,SOCIAL))
        self.assertIsNone(self.d.round_completed("wrong",1,SOCIAL))
        for i in range(1,total+1):
            self.clock.step(2)
            self.assertIsNone(self.d.tick(SOCIAL))
            result=self.d.round_completed(token,i,SOCIAL)
            self.assertEqual(result.kind,"completed" if i==total else "round")
            self.assertEqual((result.round_no,result.rounds),(i,total))
            self.assertIsNone(self.d.round_completed(token,i,SOCIAL))
        self.assertIsNone(self.d.active)
        self.assertEqual(self.d.mood().kind,"pleased")
        self.assertTrue(1200<=self.d.next_due-self.clock.now<=2400)

    def test_decline_and_visible_timeout_differ(self):
        token=self.show()
        declined=self.d.respond(token,"decline",SOCIAL)
        self.assertEqual(declined.kind,"declined")
        self.assertIn(declined.emotion,EMOTIONS)
        self.assertIsNone(self.d.active)
        self.assertIsNone(self.d.respond(token,"decline",SOCIAL))
        self.make()
        token=self.show()
        answer=None
        for _ in range(27):
            self.clock.step(1)
            answer=self.d.tick(SOCIAL)
            if answer:break
        self.assertEqual(answer.kind,"timeout")
        self.assertEqual(answer.reason,"visible_timeout")
        self.assertIn(answer.emotion,{"neutral","disappointed"})
        self.assertIsNone(self.d.active)
        self.assertIsNone(self.d.respond(token,"accept",SOCIAL))
        self.assertNotIn("不理",answer.line)

    def test_every_obstruction_is_neutral_cancellation(self):
        flags={"quiet":True,"visible":False,"blocked":True,"dragging":True,
               "holding":True,"priority":True,"paused":True,"enabled":False}
        for field,value in flags.items():
            self.make()
            token=self.show()
            self.clock.step(2)
            ctx=replace(SOCIAL,**{field:value})
            event=self.d.tick(ctx)
            self.assertEqual(event.kind,"cancelled")
            self.assertEqual(event.emotion,"neutral")
            self.assertIsNone(self.d.active)
            self.assertIsNone(self.d.mood())
            self.assertIsNone(self.d.respond(token,"accept",SOCIAL))
        self.make()
        self.show()
        event=self.d.tick(replace(SOCIAL,busy="shop"))
        self.assertEqual(event.reason,"busy")
        self.assertEqual(self.d.tick(IDLE),None)

    def test_second_actual_toy(self):
        self.make(available=("paper_butterfly",))
        token=self.show()
        e=self.d.respond(token,"accept",SOCIAL)
        self.assertEqual(e.toy,"paper_butterfly")
        self.assertIn(e.rounds,(2,3))
        self.assertIsNone(self.d.start_play("paper_boat",IDLE))

    def test_manual_play_cancel_and_round_order(self):
        e=self.d.start_play("ball",IDLE)
        self.assertEqual(e.kind,"accepted")
        self.assertEqual(self.d.budget_snapshot()["shown"],0)
        self.assertIsNone(self.d.start_play("paper_butterfly",IDLE))
        self.d.round_completed(e.token,1,SOCIAL)
        cancel=self.d.cancel("exit")
        self.assertEqual(cancel.kind,"cancelled")
        self.assertIsNone(self.d.round_completed(e.token,2,SOCIAL))
        self.assertIsNone(self.d.cancel())
        self.assertIsNone(self.d.start_play("unknown",IDLE))

    def test_touch_repeat_hotspots_and_busy_reaction(self):
        e=self.d.decide_touch("head",IDLE)
        self.assertEqual(e.emotion,"pleased")
        self.assertIsNone(self.d.decide_touch("head",IDLE))
        self.assertIsNone(self.d.decide_touch("toy",IDLE)) # only explicit invitation response
        for i in range(3):
            self.clock.step(1)
            e=self.d.decide_touch("head",IDLE)
        self.assertEqual(e.emotion,"annoyed")
        m=self.d.mood()
        self.assertTrue(3<=m.short_until-m.started_at<=7)
        self.assertTrue(30<=m.until-m.started_at<=90)
        self.clock.step(91)
        self.assertIsNone(self.d.mood())
        self.make()
        t=self.d.decide_touch("tail",SocialContext(busy="read",stage="hold"))
        self.assertTrue(t.preserve_scene)
        self.assertEqual(t.reason,"busy_touch")
        self.assertEqual(t.emotion,"annoyed")
        self.clock.step(1)
        q=self.d.decide_touch("head",SocialContext(quiet=True,busy="sleep"))
        self.assertEqual(q.emotion,"pleased")
        self.assertEqual(q.line,"")
        self.assertTrue(q.preserve_scene)

    def test_ordinary_touch_does_not_accept_invite(self):
        token=self.show()
        self.clock.step(1)
        touch=self.d.decide_touch("head",SOCIAL)
        self.assertEqual(touch.kind,"touch")
        self.assertEqual(touch.cancelled_token,token)
        self.assertIsNone(self.d.active)
        self.assertIsNone(self.d.respond(token,"accept",SOCIAL))

    def test_monotonic_system_jump_and_wall_rollback(self):
        self.show()
        self.clock.step(50)
        event=self.d.tick(SOCIAL)
        self.assertEqual(event.kind,"cancelled")
        self.assertEqual(event.reason,"clock_jump")
        self.assertEqual(event.emotion,"neutral")
        self.assertEqual(self.d.budget_snapshot()["shown"],1)
        self.clock.day-=timedelta(days=1)
        self.assertEqual(self.d.budget_snapshot()["shown"],1)
        self.clock.now-=100
        self.assertIsNone(self.d.tick(IDLE))
        self.assertTrue(self.d.next_due>=self.clock.now)

    def test_daily_and_session_limits_and_export(self):
        self.make(interval=(0,0),day_limit=3,session_limit=4)
        for i in range(3):
            token=self.show()
            self.d.respond(token,"decline",SOCIAL)
            self.clock.step(1)
        self.assertIsNone(self.d.tick(IDLE))
        snapshot=self.d.budget_snapshot()
        self.assertEqual(snapshot["shown"],3)
        self.make(interval=(0,0),day_limit=3,budget=snapshot)
        self.assertIsNone(self.d.tick(IDLE))
        self.clock.day+=timedelta(days=1)
        self.assertEqual(self.d.budget_snapshot()["shown"],0)
        self.assertTrue(self.show())

    def test_timeout_round_cancel_is_not_declined_or_completed(self):
        token=self.accept()
        event=None
        for _ in range(32):
            self.clock.step(1)
            event=self.d.tick(SOCIAL)
            if event:break
        self.assertEqual(event.kind,"cancelled")
        self.assertEqual(event.reason,"play_timeout")
        self.assertIsNone(self.d.round_completed(token,1,SOCIAL))

if __name__=="__main__":
    unittest.main()
