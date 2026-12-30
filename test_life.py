"""Focused life-state migration, safe satiety, rewards and one-time activity tests."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from state import GameState, LIFE_FOODS, LIFE_ACTIVITIES, VERSION, LIFE_HUNGER_THRESHOLD

class LifeRules(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)/"save.json"
        self.now = 1740000000.
        self.clock = patch("state.time.time", side_effect=lambda: self.now)
        self.clock.start()
        self.addCleanup(self.clock.stop)
        self.state = GameState(self.path)

    def test_v2_migration_and_offline_gentle(self):
        self.path.write_text(json.dumps({"version": 2, "seeds":["sunflower","violet"],
                                         "journal":{"ears":"2025-02-01"}, "settings":{"life_wander":True}}),encoding="utf-8")
        state=GameState(self.path)
        self.assertEqual(state.data["version"],VERSION)
        self.assertIn("violet",state.data["seeds"])
        self.assertTrue(state.settings["life_wander"])
        hunger=state.life["fullness"]
        state.settings["life_auto"]=False
        self.now += 86400
        state.life_tick(online=False)
        self.assertEqual(state.life["fullness"],hunger)
        state.life_tick(online=True)
        self.assertEqual(state.life["fullness"],hunger)
        self.now += 45
        state.life_tick(online=True)
        self.assertAlmostEqual(state.life["fullness"],hunger-.5)
        self.now += 86400
        state.life_tick(online=True)
        self.assertAlmostEqual(state.life["fullness"],hunger-.5)
        state.save()
        fresh=GameState(self.path)
        self.assertAlmostEqual(fresh.life["fullness"],hunger-.5)
        self.assertTrue(fresh.settings["life_wander"])

    def test_v21_preference_migration_validated_and_persistent(self):
        old={"version":2,"seeds":["sunflower","violet"],"settings":{"life_wander":True,
             "future_option":"untouched"},"journal":{"ears":"2025-02-01"}}
        self.path.write_text(json.dumps(old),encoding="utf-8")
        state=GameState(self.path)
        self.assertIs(state.settings["life_visitors"],True)
        self.assertEqual(state.settings["life_preference"],"natural")
        state.settings["life_visitors"]=False
        state.settings["life_preference"]="garden"
        state.save()
        restored=GameState(self.path)
        self.assertIs(restored.settings["life_visitors"],False)
        self.assertEqual(restored.settings["life_preference"],"garden")
        self.assertIs(restored.settings["life_wander"],True)
        self.assertEqual(restored.settings["future_option"],"untouched")
        self.assertIn("ears",restored.data["journal"])
        self.assertIn("violet",restored.data["seeds"])
        old["settings"].update(life_visitors=1,life_preference=["read"])
        self.path.write_text(json.dumps(old),encoding="utf-8")
        restored=GameState(self.path)
        self.assertIs(restored.settings["life_visitors"],True)
        self.assertEqual(restored.settings["life_preference"],"natural")

    def test_v21_readonly_desktop_context_and_idle_preference(self):
        s=self.state
        s.plant(0,"sunflower")
        s.rename(0,"太阳黑子")
        self.assertEqual(s.desktop_context()["named_flowers"],("太阳黑子",))
        self.assertEqual(s.desktop_context()["visitors"],())
        self.now+=120
        s.life_tick(online=False)
        ecology=s.data["ecology"]
        self.assertIn("sparrow",s.desktop_context()["visitors"])
        self.assertIn("bee",s.desktop_context()["visitors"])
        ecology["theme"]="night"
        self.assertEqual(s.desktop_context()["theme"],"night")
        self.assertNotIn("bee",s.desktop_context()["visitors"])
        self.assertIn("bee",ecology["visitors"]) # once discovered; day scene now ineligible
        before=json.dumps(s.data,sort_keys=True)
        context=s.desktop_context()
        context["theme"]="morning";context["visitors"]=()
        self.assertEqual(json.dumps(s.data,sort_keys=True),before)
        self.assertEqual(s.desktop_context()["theme"],"night")
        life=s.life
        economy=(life["coins"],dict(life["foods"]),dict(life["completed"]))
        for pref, animation in (("read","read"),("garden","garden"),("nap","sleep")):
            s.settings["life_preference"]=pref
            life["ambient_due"]=self.now-1
            with patch("state.random.random",return_value=0.0):
                result=s.life_tick(online=True)
            self.assertEqual(result["event"],"ambient")
            self.assertEqual(result["animation"],animation)
            self.assertIsNone(life["activity"])
            self.assertEqual((life["coins"],life["foods"],life["completed"]),economy)
        s.save()
        reread=GameState(self.path)
        self.assertEqual(reread.desktop_context()["preference"],"nap")
        self.assertEqual(reread.desktop_context()["theme"],"night")

    def test_autonomous_eat_and_empty_pantry_requires_paid_cookie(self):
        s=self.state
        s.life["fullness"]=43
        r=s.life_tick(online=True)
        self.assertEqual(r["event"],"auto_eat")
        self.assertEqual(s.life["foods"]["cookie"],3)
        self.assertGreater(s.life["fullness"], LIFE_HUNGER_THRESHOLD)
        self.assertIn("life_snack",s.data["memories"])
        self.now += 200
        s.life["foods"]={k:0 for k in LIFE_FOODS}
        s.life["fullness"]=42
        s.life["coins"]=0
        self.assertEqual(s.life_tick(online=True)["event"],"food_request")
        self.now +=15
        self.assertIsNone(s.life_tick(online=True))
        fullness=s.life["fullness"]
        denied=s.feed_food()
        self.assertEqual(denied["event"],"feed_denied")
        self.assertFalse(denied["ok"])
        self.assertNotIn("receipt_id",denied)
        self.assertEqual(s.life["coins"],0)
        self.assertEqual(s.life["foods"]["cookie"],0)
        self.assertEqual(s.life["fullness"],fullness)
        self.assertIn("life_snack", GameState(self.path).data["memories"])
        self.assertFalse(s.buy_food("cookie")["ok"])
        s.life["coins"]=4
        self.assertTrue(s.buy_food("cookie",2)["ok"])
        self.assertEqual(s.life["coins"],0)
        self.assertTrue(s.feed_food("cookie")["ok"])
        self.assertEqual(s.life["foods"]["cookie"],1)
        # Original playful second-cookie discovery still requires real stock.
        self.assertEqual(s.feed_food()["event"],"feed_skipped")
        self.assertIn("cookie",s.data["journal"])

    def test_shop_equipment_and_decor_purchase_no_duplicate(self):
        s=self.state
        r=s.buy_food("seed",2)
        self.assertTrue(r["ok"]); self.assertEqual(s.life["coins"],14)
        self.assertEqual(s.life["foods"]["seed"],4)
        self.assertFalse(s.buy_food("cake",99)["ok"])
        self.assertTrue(s.buy_wearable("leaf_pin")["ok"])
        self.assertEqual(s.life["equipped"],"leaf_pin")
        self.assertFalse(s.buy_wearable("leaf_pin")["ok"])
        self.assertTrue(s.equip_wearable(None)["ok"])
        s.life["coins"]=20
        self.assertTrue(s.buy_decor("lamp")["ok"])
        self.assertEqual(s.life["coins"],11)
        self.assertFalse(s.buy_decor("lamp")["ok"])
        restored=GameState(self.path)
        self.assertIn("leaf_pin",restored.life["owned"])
        self.assertIsNone(restored.life["equipped"])
        self.assertEqual(restored.life["coins"],11)
        self.assertIn("lamp",restored.data["decor"])

    def test_activity_offline_settlement_once_cancel_and_garden_link(self):
        s=self.state
        self.assertTrue(s.begin_activity("read")["ok"])
        self.assertFalse(s.begin_activity("shop")["ok"])
        self.assertTrue(s.cancel_activity()["ok"])
        self.assertEqual(s.life["coins"],20)
        s.plant(0,"sunflower");s.water(0)
        s.pots[0]["ready_at"]=self.now+100000
        s.begin_activity("garden")
        self.now += LIFE_ACTIVITIES["garden"][1]+1
        reopened=GameState(self.path)
        self.assertEqual(reopened.life_tick(online=False)["event"],"activity_complete")
        self.assertEqual(reopened.life["coins"],24)
        self.assertEqual(reopened.life["fullness"],57.)
        self.assertIsNone(reopened.life["activity"])
        self.assertEqual(reopened.pots[0]["ready_at"],0)
        self.assertEqual(reopened.life["completed"]["garden"],1)
        self.assertIn("life_garden",reopened.data["memories"])
        self.assertIsNone(reopened.life_tick(online=False))
        again=GameState(self.path)
        self.assertIsNone(again.life_tick(online=False));self.assertEqual(again.life["coins"],24)
        again.begin_activity("shop")
        self.now+=LIFE_ACTIVITIES["shop"][1]+1
        self.assertEqual(again.life_tick(online=False)["event"],"activity_complete")
        self.assertEqual(again.life["coins"],31)
        self.assertIn("life_shop",again.data["memories"])

    def test_quiet_bubbles_automatic_disabled_and_no_hunger_death(self):
        s=self.state
        s.settings["life_bubbles"]=False
        s.life["ambient_due"]=self.now-1
        self.assertEqual(s.life_tick(online=True)["text"],"")
        s.settings["life_auto"]=False
        s.life["fullness"]=20.1
        self.now+=90
        self.assertIsNone(s.life_tick(online=True))
        self.assertEqual(s.life["fullness"],20.)
        self.assertEqual(s.life["foods"]["cookie"],4)
        s.begin_activity("nap")
        self.now+=90
        r=s.life_tick(online=True)
        self.assertEqual(r["event"],"activity_complete")
        self.assertEqual(r["text"],"")
        self.assertEqual(s.life["coins"],20)

    def test_hunger_reminders_stop_and_locked_prizes_not_sold(self):
        s=self.state;s.life["foods"]={k:0 for k in LIFE_FOODS};s.life["fullness"]=50
        self.assertEqual(s.life_tick(online=True)["event"],"food_request")
        self.now+=1000
        r=s.life_tick(online=True)
        self.assertTrue(r is None or r["event"]!="food_request")
        s.life["fullness"]=32
        self.now+=1000
        self.assertEqual(s.life_tick(online=True)["event"],"food_request")
        self.assertEqual(s.life["request_stage"],2)
        self.now+=1000
        r=s.life_tick(online=True)
        self.assertTrue(r is None or r["event"]!="food_request")
        self.assertEqual(GameState(self.path).life["request_stage"],2)
        self.assertFalse(s.buy_decor("bells")["ok"])
        self.assertNotIn("bells",s.data["decor"])
        s.award_game("path",dict(won=True,level="easy",seed=55,collected=2,total=2,steps=12,perfect=True))
        self.assertIn("bells",s.data["decor"])
        s.buy_food("cookie")
        self.assertEqual(s.life["request_stage"],0)

    def test_outdoor_grows_offline_and_merges_real_bloom_collection(self):
        from garden_ecology import flower
        state=self.state
        original=state.data["ecology"]
        self.assertFalse(state.data["blooms"])
        self.now+=120
        self.assertIsNone(state.life_tick(online=False))
        self.assertIs(state.data["ecology"],original)
        self.assertIn("sunflower",original["grown"])
        self.assertIn("sunflower",state.data["blooms"])
        self.assertTrue(original["visitors"])
        self.assertIn("daisy",state.data["seeds"]) # starter guest unlocks the next species
        original["cells"][12]=flower("sunflower",progress=90)
        self.now+=120
        state.life_tick(online=False)
        self.assertIn("sun_trail",original["orders"])
        self.assertNotIn("first_trail",state.data["badges"])
        self.assertIn("lamp",state.data["decor"])
        self.assertIn("first_bloom",state.data["memories"])
        self.assertNotIn("bloom",state.data["journal"]) # indoor naming remains separate
        self.assertEqual(state.life["fullness"],57.)
        fresh=GameState(self.path)
        self.assertIn("sunflower",fresh.data["ecology"]["grown"])
        self.assertIn("sunflower",fresh.data["blooms"])
        self.assertTrue(fresh.data["ecology"]["visitors"])

    def test_bouquet_milestones_are_idempotent_and_recoverable(self):
        state=self.state
        def result(seed,customer, tier=1, perfect=False, hints=0):
            return dict(won=True, level="easy", seed=seed, tier=tier,
                        perfect=perfect, hints=hints, customer=customer, flowers=["sunflower"])
        initial=state.life["coins"]
        state.award_game("bouquet", result(1,"松鼠",1)|{"won":False})
        self.assertEqual(state.life["coins"],initial)
        state.award_game("bouquet",result(1,"松鼠"))
        self.assertEqual(state.life["coins"],initial+3)
        state.award_game("bouquet",result(1,"松鼠"))
        self.assertEqual(state.life["coins"],initial+3)
        # Hint-assisted work can improve record but must not award the no-hint medal.
        state.award_game("bouquet",result(1,"松鼠",3,True,1))
        self.assertNotIn("bouquet_master",state.data["badges"])
        state.award_game("bouquet",result(1,"松鼠",3,True,0))
        self.assertEqual(state.life["coins"],initial+5)
        state.award_game("bouquet",result(2,"小鸟"))
        state.award_game("bouquet",result(3,"兔子"))
        self.assertEqual(state.life["coins"],initial+8)
        for seed in range(4,7):
            state.award_game("bouquet",result(seed,"兔子"))
        self.assertEqual(state.life["coins"],initial+12)
        state.award_game("bouquet",result(7,"松鼠"))
        self.assertEqual(state.life["coins"],initial+12)
        restored=GameState(self.path)
        self.assertEqual(restored.life["coins"],initial+12)
        self.assertEqual(len(restored.data["bouquet_wins"]),7)
        self.assertEqual(restored.data["bouquet_wins"]["bouquet:v1:easy:00000001"],3)
        self.assertTrue({"bouquet_first","bouquet_letters","bouquet_master","bouquet_collection"}.issubset(restored.data["memories"]))

if __name__=="__main__":
    unittest.main()
