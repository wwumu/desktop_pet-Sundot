"""Paid virtual food and autonomous self-care through domain and Qt entrypoint."""
from __future__ import annotations
import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
import time
import unittest
from datetime import datetime
from unittest.mock import patch
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from state import GameState,LIFE_FOODS,LIFE_ACTIVITIES,LIFE_AUTO_WORK_COOLDOWN,LIFE_EMPTY_WALLET_WAIT
import test_life as state_fixture
import test_social_integration as qt_fixture

def empty(state,coins,fullness=42.):
    state.life["foods"]={key:0 for key in LIFE_FOODS}
    state.life["coins"]=coins
    state.life["fullness"]=fullness
    state.life["last_ate"]=0.
    state.life["request_stage"]=0

class EconomyRules(unittest.TestCase):
    def setUp(self):
        self.fx=state_fixture.LifeRules()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.s=self.fx.state

    def tick(self,seconds=15,online=True,allowed=True):
        self.fx.now+=seconds
        return self.s.life_tick(now=self.fx.now,online=online,economy_allowed=allowed)

    def test_paid_one_portion_separate_meal_and_no_automatic_hoard(self):
        s=self.s
        empty(s,4,90)
        self.tick()
        self.tick()
        self.assertEqual(s.life["foods"]["cookie"],0)
        self.assertEqual(s.life["coins"],4)
        s.life["fullness"]=42.
        with patch("state.random.choices",return_value=["cookie"]):
            result=self.tick()
        self.assertEqual(result["event"],"food_purchased")
        self.assertEqual(s.life["coins"],2)
        self.assertEqual(s.life["foods"]["cookie"],1)
        self.assertNotIn("consumed_at",result)
        self.assertNotIn("receipt_id",result)
        self.assertLess(s.life["fullness"],43)
        meal=self.tick()
        self.assertEqual(meal["event"],"auto_eat")
        self.assertEqual(meal["food_id"],"cookie")
        self.assertEqual(s.life["foods"]["cookie"],0)
        self.assertEqual(s.life["coins"],2)
        self.assertGreater(s.life["fullness"],53)
        self.tick();self.tick()
        self.assertEqual(s.life["coins"],2)
        self.assertEqual(s.life["foods"]["cookie"],0)

    def test_all_three_affordable_with_positive_weights_and_hunger_matters(self):
        s=self.s
        def select(coins,fullness,choice,expected):
            empty(s,coins,fullness);s.life["activity"]=None
            s._life_online=True;s._sleeping=False;s.life["last_tick"]=self.fx.now
            with patch("state.random.choices",return_value=[choice]) as pick:
                result=self.tick()
            args=pick.call_args
            self.assertEqual(args.args[0],expected)
            weights=args.kwargs["weights"]
            self.assertTrue(all(w>0 for w in weights))
            self.assertEqual(result["event"],"food_purchased")
            self.assertEqual(s.life["coins"],coins-LIFE_FOODS[choice][1])
            self.assertEqual(s.life["foods"][choice],1)
            self.assertEqual(sum(s.life["foods"].values()),1)
            return dict(zip(expected,weights))
        select(2,42,"cookie",["cookie"])
        select(3,42,"seed",["cookie","seed"])
        for key in LIFE_FOODS:
            select(12,35,key,list(LIFE_FOODS))
        shallow=select(12,53,"cookie",list(LIFE_FOODS))
        deep=select(12,20,"cake",list(LIFE_FOODS))
        # Deeper hunger raises cake's relative appeal, but all candidates
        # remain possible; a small wallet never enters the expensive list.
        self.assertGreater(deep["cake"]/deep["cookie"],shallow["cake"]/shallow["cookie"])

    def test_broke_job_once_offline_completion_and_cancel_cooldown_migration(self):
        s=self.s
        empty(s,1)
        # This rule test represents an awake, free pet. Unrelated ambient
        # sleep is randomly offered on the first tick at +45s and can make
        # _sleeping true, legitimately postponing the economy. Keep that
        # independent event out of this deterministic cooldown test.
        s.life["ambient_due"]=self.fx.now+10000
        self.tick(online=False)
        self.s.save()
        self.assertNotIn("activity_start",str(self.tick(online=False)))
        self.tick() # first online tick cannot start new economy operation
        result=self.tick()
        self.assertEqual(result["event"],"activity_start")
        self.assertEqual(s.life["activity"]["id"],"shop")
        self.assertEqual(s.life["coins"],1)
        started=s.life["last_auto_work"]
        self.assertEqual(s.life["activity"]["ends_at"]-started,LIFE_ACTIVITIES["shop"][1])
        self.assertTrue(s.cancel_activity(now=self.fx.now)["ok"])
        self.s=s=GameState(self.fx.path)
        self.assertEqual(s.life["last_auto_work"],started)
        s.life["ambient_due"]=self.fx.now+10000
        self.assertIsNone(self.tick()) # first online tick
        request=self.tick()
        self.assertEqual(request["event"],"food_request")
        self.assertIsNone(s.life["activity"])
        self.assertEqual(s.life["coins"],1)
        # The request retimes the ambient pool; exclude it after the event,
        # not only before it, since a random idle nap legitimately gates work.
        s.life["ambient_due"]=self.fx.now+10000
        self.assertIsNone(self.tick(LIFE_AUTO_WORK_COOLDOWN)) # continuity gap
        result=self.tick()
        self.assertEqual(result["event"],"activity_start")
        self.assertEqual(s.life["activity"]["id"],"shop")
        self.assertEqual(s.life["coins"],1)
        self.s=s=GameState(self.fx.path)
        result=self.tick(LIFE_ACTIVITIES["shop"][1]+1,online=False)
        self.assertEqual(result["event"],"activity_complete")
        self.assertEqual(s.life["coins"],8)
        self.assertEqual(s.life["completed"]["shop"],1)
        self.assertIsNone(self.tick(online=False))
        self.assertEqual(s.life["coins"],8)
        self.assertIsNone(s.life["activity"])
        self.s=s=GameState(self.fx.path)
        self.assertIsNone(self.tick(online=False))
        self.assertEqual(s.life["coins"],8)

    def test_wallet_zero_delay_and_scene_gate(self):
        s=self.s
        s.life["coins"]=1;s.life["fullness"]=90.;s.life["ambient_due"]=self.fx.now+10000
        self.tick()
        for _ in range(5):self.tick(60)
        self.assertIsNone(s.life["activity"])
        s.life["coins"]=0
        self.tick(15);self.tick(LIFE_EMPTY_WALLET_WAIT-60 if LIFE_EMPTY_WALLET_WAIT<=150 else 60)
        self.assertIsNone(s.life["activity"])
        self.tick(60);self.tick(60,allowed=False)
        self.assertIsNone(s.life["activity"])
        s.settings["life_auto"]=False
        self.tick();self.assertIsNone(s.life["activity"])
        s.settings["life_auto"]=True;s.settings["quiet"]=True
        self.tick();self.assertIsNone(s.life["activity"])
        s.settings["quiet"]=False
        self.assertEqual(self.tick()["event"],"activity_start")
        self.assertEqual(s.life["activity"]["id"],"shop")

class EconomyQt(unittest.TestCase):
    def setUp(self):
        self.fx=qt_fixture.SocialIntegration()
        self.fx.setUp()
        self.addCleanup(self.fx.tearDown)
        self.app,self.p,self.s=self.fx.app,self.fx.pet,self.fx.state
        self.fx.rest()
        self.clock=time.time()
        self.s._life_online=True
        self.s.life["last_tick"]=self.clock
        self.s.life["ambient_due"]=self.clock+10000

    def tick(self,seconds=15):
        self.clock+=seconds
        with patch("state.time.time",return_value=self.clock):
            self.app.tick_life()
        self.p._idle_timer.stop()

    def safe(self):
        p=self.p
        p._bubble.dismiss();p._quick.dismiss();p._clear_hover()
        p._idle_timer.stop();p._direct_until=0.;p._settling_until=0.
        p._user_activity=time.monotonic()-30
        p._ambient_events.clear();p._ambient_pending=None;p._ambient_timer.stop()
        self.fx.drain()

    def test_actual_panel_menu_and_manual_paid_feed(self):
        s,app,p=self.s,self.app,self.p
        empty(s,4)
        app.sync_pet_life();app.sync_menu()
        self.assertFalse(app.food_actions["cookie"].isEnabled())
        self.assertIn("缺货",app.food_actions["cookie"].text())
        app.open_panel("life")
        panel=app.panels["life"];panel.refresh()
        _,feed,buy,_=panel.food_rows["cookie"]
        self.assertFalse(feed.isEnabled())
        self.assertTrue(buy.isEnabled())
        self.assertEqual(feed.text(),"缺货")
        self.tick()
        self.assertEqual(s.life["coins"],4) # visible life panel blocks auto
        self.assertEqual(s.life["foods"]["cookie"],0)
        QTest.mouseClick(buy,Qt.MouseButton.LeftButton)
        self.assertEqual(s.life["coins"],2)
        self.assertEqual(s.life["foods"]["cookie"],1)
        self.assertTrue(feed.isEnabled())
        self.assertEqual(feed.text(),"喂一份")
        panel.close()
        self.safe()
        app.sync_menu()
        self.assertTrue(app.food_actions["cookie"].isEnabled())
        app.food_actions["cookie"].trigger()
        self.assertEqual(s.life["coins"],2)
        self.assertEqual(s.life["foods"]["cookie"],0)
        self.assertEqual(sum(row.count for row in self.fx.entries("food","cookie")),1)
        self.assertFalse(app.life_action("feed_food","cookie")["ok"])
        self.assertEqual(sum(row.count for row in self.fx.entries("food","cookie")),1)
        self.safe()
        p.show_quick_actions()
        self.assertFalse(p._quick.feed_button.isEnabled())
        self.assertEqual(p._quick.feed_button.title,"零食篮空")

    def test_actual_self_care_buy_eat_and_shop_job_no_duplicate_receipt(self):
        s,p,app=self.s,self.p,self.app
        # Deliberately cross a local midnight instead of relying on the
        # machine's current day to coincide with simulated receipt dates.
        self.clock=datetime.now().replace(hour=23,minute=56,second=0,microsecond=0).timestamp()
        s._life_clock(self.clock)
        s.life["last_tick"]=self.clock
        s.life["ambient_due"]=self.clock+10000
        meal_day=datetime.fromtimestamp(self.clock).date().isoformat()
        empty(s,4);app.sync_pet_life();self.safe()
        self.assertTrue(p.can_self_care())
        with patch("state.random.choices",return_value=["seed"]):
            self.tick()
        self.assertEqual(app.last_life_result["event"],"food_purchased")
        self.assertEqual(s.life["coins"],1);self.assertEqual(s.life["foods"]["seed"],1)
        self.assertEqual(self.fx.entries("food","seed",day=meal_day),[])
        self.safe();self.tick()
        self.assertEqual(app.last_life_result["event"],"auto_eat")
        self.assertEqual(app.last_life_result["food_id"],"seed")
        self.assertEqual(s.life["foods"]["seed"],0)
        self.assertTrue(any(p._art.seat_groups.get(f,"").startswith("episode_eat_seed") for f,_,_ in p._clip))
        self.assertEqual(sum(row.count for row in self.fx.entries("food","seed",day=meal_day)),1)
        self.fx.drain();self.safe()
        empty(s,1);app.sync_pet_life();self.safe()
        # No automatic new job while an actual read job is active.
        with patch("state.time.time",return_value=self.clock):
            self.assertTrue(app.life_action("begin_activity","read")["ok"])
        self.safe();self.tick()
        self.assertEqual(s.life["activity"]["id"],"read")
        self.assertEqual(s.life["coins"],1)
        with patch("state.time.time",return_value=self.clock):
            self.assertTrue(app.life_action("cancel_activity")["ok"])
        self.safe();self.assertTrue(p.can_self_care())
        self.tick()
        self.assertEqual(s.life["activity"]["id"],"shop")
        self.assertEqual(p._life_activity,"shop")
        self.assertEqual(s.life["coins"],1)
        self.assertEqual(self.fx.entries("activity","shop"),[])
        self.safe();self.tick()
        self.assertEqual(s.life["coins"],1)
        self.assertEqual(self.fx.entries("activity","shop"),[])
        self.assertEqual(s.life["activity"]["id"],"shop")
        # Hide, settle genuine old job once, never start a second offline.
        completed_day=datetime.fromtimestamp(s.life["activity"]["ends_at"]).date().isoformat()
        self.assertNotEqual(meal_day,completed_day)
        with patch("state.time.time",return_value=self.clock):
            app.toggle_pet()
        self.assertFalse(p.isVisible())
        self.tick(LIFE_ACTIVITIES["shop"][1]+10)
        self.assertEqual(s.life["coins"],8)
        self.assertEqual(s.life["completed"]["shop"],1)
        self.assertIsNone(s.life["activity"])
        self.assertEqual(sum(row.count for row in self.fx.entries("activity","shop",day=completed_day)),1)
        self.tick()
        self.assertEqual(s.life["coins"],8)
        self.assertIsNone(s.life["activity"])
        self.assertEqual(sum(row.count for day in app.journal.dates()
                             for row in self.fx.entries("activity","shop",day=day)),1)

if __name__=="__main__":
    unittest.main()
