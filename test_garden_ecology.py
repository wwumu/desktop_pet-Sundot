"""High-signal workshop rules: starter visitor, pigment and layout safety."""
from pathlib import Path
import copy
import tempfile
import unittest
import garden_ecology as e
from state import GameState

class WorkshopRules(unittest.TestCase):
    def test_starter_field_invites_first_friends_without_minigame(self):
        data=e.restore_ecology(now=1000)
        events=e.advance(data,["sunflower"],now=1100)
        self.assertIn("bee",data["visitors"])
        self.assertIn("sparrow",data["visitors"])
        self.assertEqual(data["cells"][6]["progress"],100)
        self.assertTrue(any("奶油雏菊" in x for x in events))
        with tempfile.TemporaryDirectory() as tmp:
            state=GameState(Path(tmp)/"save.json")
            state.data["ecology"]=data
            state.save()
            saved=GameState(state.path)
            self.assertIn("bee",saved.data["ecology"]["visitors"])
            self.assertIn("daisy",saved.data["seeds"])

    def test_variant_and_nursery_are_permanent(self):
        d=e.restore_ecology(now=1000);seeds=list(e.SPECIES)
        d["cells"]=[None]*e.COUNT
        for i,k in [(6,"sunflower"),(7,"daisy")]:
            self.assertTrue(e.place(d,i,"flower",k,seeds=seeds)[0])
            d["cells"][i]["progress"]=100
        e.advance(d,seeds,now=1000)
        self.assertIn("apricot",d["variants"])
        uid=d["cells"][7]["uid"]
        self.assertTrue(e.remove(d,7)[0])
        self.assertTrue(e.place(d,13,"flower","daisy",seeds=seeds)[0])
        self.assertEqual(d["cells"][13]["uid"],uid)
        self.assertTrue(e.recolor(d,13,"apricot")[0])
        self.assertEqual(d["cells"][13]["progress"],100)

    def test_independent_field_route_unlocks_all_six_without_game_rewards(self):
        with tempfile.TemporaryDirectory() as tmp:
            state=GameState(Path(tmp)/"save.json")
            d=state.data["ecology"]
            self.assertEqual(state.data["seeds"],["sunflower"])
            self.assertFalse(e.ecology_seed_rewards(d))
            def grow(seconds=120):
                events=e.advance(d,state.data["seeds"],now=d["last_update"]+seconds)
                self.assertTrue(state.save())
                return events
            self.assertTrue(any("奶油雏菊" in x for x in grow()))
            self.assertEqual(set(state.data["seeds"]),{"sunflower","daisy"})
            self.assertTrue(e.place(d,5,"flower","daisy",seeds=state.data["seeds"])[0])
            self.assertTrue(any("铃兰紫" in x for x in grow()))
            self.assertIn("sun_trail",d["orders"])
            self.assertIn("apricot",d["variants"])
            self.assertEqual(set(state.data["seeds"]),{"sunflower","daisy","violet"})
            self.assertTrue(e.place(d,8,"habitat","bench",decor=state.data["decor"])[0])
            grow(0)
            self.assertIn("water_rest",d["orders"])
            self.assertTrue(e.place(d,13,"habitat","pond",decor=state.data["decor"])[0])
            self.assertTrue(e.place(d,12,"flower","violet",seeds=state.data["seeds"])[0])
            events=grow()
            self.assertIn("frog",d["visitors"])
            self.assertIn("three_colors",d["orders"])
            self.assertTrue(any("晚霞罂粟" in x and "薄雾风铃" in x for x in events))
            self.assertEqual(set(state.data["seeds"]),set(e.SPECIES))
            self.assertEqual(len(state.data["seeds"]),len(e.SPECIES))
            self.assertFalse(state.data["claimed"])
            self.assertFalse(state.data["curated_wins"])
            self.assertFalse(state.data["catch_achievements"])
            for key in ("first_trail","all_seeds","wind_dancer"):
                self.assertNotIn(key,state.data["badges"])
            self.assertEqual(grow(),[])
            recovered=GameState(state.path)
            self.assertEqual(set(state.data["seeds"]),set(recovered.data["seeds"]))
            self.assertEqual(len(recovered.data["seeds"]),len(e.SPECIES))

    def test_blueprint_scene_is_mature_illustration_not_a_progress_save(self):
        d=e.restore_ecology(now=1000)
        d["cells"][6]["progress"]=42.5
        self.assertTrue(e.save_blueprint(d,0,"晴天")[0])
        before=copy.deepcopy(d)
        preview=e.blueprint_scene(d["blueprints"][0])
        self.assertEqual(preview["cells"][6]["progress"],100.)
        self.assertNotIn("last_update",preview)
        self.assertNotIn("uid",preview["cells"][6])
        preview["cells"][6]["item"]="daisy"
        preview["cells"][7]=None
        self.assertEqual(d,before)
        self.assertEqual(d["cells"][6]["progress"],42.5)

    def test_blueprint_reuses_growth_stashes_leftovers_and_restores(self):
        d=e.restore_ecology(now=1000);seeds=list(e.SPECIES)
        d["cells"]=[None]*e.COUNT
        self.assertTrue(e.place(d,6,"flower","sunflower",seeds=seeds)[0])
        old_uid=d["cells"][6]["uid"];d["cells"][6]["progress"]=90
        self.assertTrue(e.save_blueprint(d,0,"晴天")[0])
        self.assertTrue(e.move(d,6,10)[0])
        self.assertTrue(e.place(d,12,"flower","daisy",seeds=seeds)[0])
        new_uid=d["cells"][12]["uid"];d["cells"][12]["progress"]=31
        d["cells"][10]["progress"]=100
        d["theme"]="night"
        self.assertTrue(e.save_blueprint(d,1,"夜间")[0])
        self.assertTrue(e.apply_blueprint(d,0,seeds=seeds)[0])
        self.assertEqual(d["cells"][6]["uid"],old_uid)
        self.assertEqual(d["cells"][6]["progress"],100)
        self.assertEqual(d["stash"][0]["uid"],new_uid)
        self.assertEqual(d["stash"][0]["progress"],31)
        re=e.restore_ecology(d,now=1050)
        self.assertTrue(e.apply_blueprint(re,1,seeds=seeds)[0])
        self.assertEqual(re["theme"],"night")
        self.assertEqual(re["cells"][12]["uid"],new_uid)
        self.assertEqual(re["cells"][12]["progress"],31)

if __name__=="__main__":unittest.main()
