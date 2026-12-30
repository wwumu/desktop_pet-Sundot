"""Focused data/document smoke tests: growth, unique rewards and recovery."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from state import FLOWERS, GameState


class GardenRules(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.path = Path(self.scratch.name) / "save.json"
        self.state = GameState(self.path)

    def test_flower_progress_and_name_persist(self):
        tick = [1400.]
        with patch("state.time.time", side_effect=lambda: tick[0]):
            self.state.plant(0, "sunflower")
            self.state.water(0)
            self.state.water(0)
            self.assertEqual(self.state.pots[0]["stage"], 1)
            tick[0] += 4
            self.state.water(0)
            tick[0] += 7
            self.state.water(0)
        self.assertEqual(self.state.pots[0]["stage"], 3)
        self.assertEqual(self.state.pots[0]["name"], "太阳黑子")
        self.assertIn("sunspot", self.state.data["journal"])
        self.state.rename(0, "我的小太阳")
        self.assertEqual(GameState(self.path).pots[0]["name"], "我的小太阳")
        self.state.empty_pot(0)
        self.assertIsNone(GameState(self.path).pots[0])
        self.assertIn("sunflower", GameState(self.path).data["blooms"])

    def test_desk_pot_is_optional_read_only_live_sunflower_projection(self):
        self.assertFalse(self.state.settings["life_desk_prop"])
        cell=self.state.data["ecology"]["cells"][6]
        self.assertEqual(cell["item"],"sunflower")
        for progress,stage in ((0,0),(23,1),(62,2),(100,3)):
            cell["progress"]=progress
            before=json.dumps(self.state.data,sort_keys=True,ensure_ascii=False)
            self.assertEqual(self.state.desktop_context()["desk_sunflower_stage"],stage)
            self.assertEqual(json.dumps(self.state.data,sort_keys=True,ensure_ascii=False),before)
        cell["item"]="daisy"
        self.assertEqual(self.state.desktop_context()["desk_sunflower_stage"],0)
        self.state.pots[0]={"kind":"sunflower","stage":2,"name":"","ready_at":0.}
        self.assertEqual(self.state.desktop_context()["desk_sunflower_stage"],2)
        self.state.settings["life_desk_prop"]=True
        self.assertTrue(self.state.save())
        self.assertTrue(GameState(self.path).settings["life_desk_prop"])

    def test_backup_recovers_without_overwriting_sole_valid_copy(self):
        self.state.settings["position"] = [-650, 40]
        self.assertTrue(self.state.save())
        self.state.settings["quiet"] = True
        self.assertTrue(self.state.save())
        self.path.write_text("{truncated", encoding="utf-8")
        recovered = GameState(self.path)
        self.assertTrue(recovered.recovered)
        self.assertEqual(recovered.settings["position"], [-650, 40])
        before = recovered.backup.read_bytes()
        self.assertTrue(recovered.save())
        self.assertEqual(recovered.backup.read_bytes(), before)
        self.assertFalse(GameState(self.path).recovered)

    def test_retry_and_rank_upgrade_no_duplicate_claims(self):
        result = dict(level="normal", seed=4488, won=True, collected=1, total=3,
                      steps=14, budget=17, perfect=False, challenge_id="v1:map:4488", tier=1)
        self.state.award_game("path", result | {"won": False})
        self.assertFalse(self.path.exists())
        self.state.award_game("path", result)
        self.assertIn("violet", self.state.data["seeds"])
        self.assertNotIn("poppy", self.state.data["seeds"])
        state2 = GameState(self.path)
        r = state2.award_game("path", result | {"challenge_id": "same seed, another session"})
        self.assertIn("不会重复", r["text"])
        self.assertEqual(len(state2.data["claimed"]), 1)
        state2.award_game("path", result | {"perfect": True, "collected": 3, "tier": 3, "steps": 12})
        self.assertIn("poppy", state2.data["seeds"])
        self.assertIn("all_seeds", state2.data["badges"])
        self.assertEqual(list(state2.data["claimed"].values()), [2])
        self.assertEqual(list(state2.data["path_best"].values()), [12])

    def test_decor_movement_and_sleep_secret(self):
        self.state.place_decor(0, "bed")
        self.state.place_decor(1, "ball")
        self.assertIn("bed_ball", self.state.data["journal"])
        self.state.place_decor(5, "ball")
        self.assertIsNone(self.state.slots[1])
        self.assertFalse(self.state.scenes())
        self.state.interact("idle_sleep")
        self.assertEqual(self.state.interact("pat")["animation"], "sleep")
        self.assertIn("nap", self.state.data["journal"])
        self.state.interact("wake")
        self.assertEqual(self.state.interact("pat")["animation"], "happy")


    def test_catch_loss_saves_record_without_award_and_win_unlocks(self):
        result = dict(difficulty="gust", score=21, best_combo=7, challenge_id="catch-1")
        self.state.award_game("catch", result | {"won": False})
        self.assertEqual(GameState(self.path).data["catch_best"], 21)
        self.assertEqual(self.state.data["seeds"], ["sunflower"])
        self.assertFalse(self.state.data["claimed"])
        self.state.award_game("catch", result | {"won": True})
        self.assertIn("violet", self.state.data["seeds"])
        self.assertIn("bench", self.state.data["decor"])
        self.assertIn("wind_win", self.state.data["journal"])
        self.assertIn("wind_dancer", self.state.data["badges"])
        self.assertEqual(len(self.state.data["claimed"]), 1)

    def test_sleep_sync_and_visible_garden_reactions(self):
        self.state.sync_sleeping(True)
        self.assertFalse(self.path.exists())
        self.assertEqual(self.state.interact("pat")["animation"], "sleep")
        self.state.plant(0, "sunflower")
        self.assertEqual(self.state.interact("pat")["animation"], "happy")
        self.state.sync_sleeping(True)
        self.state.water(0)
        self.assertEqual(self.state.interact("pat")["animation"], "happy")
        self.state.sync_sleeping(True)
        self.state.award_game("catch", dict(won=False, difficulty="breeze", score=1))
        self.assertEqual(self.state.interact("pat")["animation"], "happy")
        self.state.sync_sleeping(True)
        self.state.award_game("unknown", {})
        self.assertEqual(self.state.interact("pat")["animation"], "sleep")
        self.assertNotIn("sleeping", json.loads(self.path.read_text(encoding="utf-8")))

    def test_partial_old_save_merges_defaults(self):
        self.path.write_text(json.dumps({"settings": {"size": "bad", "quiet": True},
                                        "seeds": ["daisy", {}, "no such thing"],
                                        "pots": [{"kind": "daisy", "stage": 100, "name": "my-pot"}]}),
                             encoding="utf-8")
        self.state = GameState(self.path)
        self.assertEqual(self.state.settings["size"], 1.)
        self.assertTrue(self.state.settings["quiet"])
        self.assertEqual(self.state.data["seeds"], ["sunflower", "daisy"])
        self.assertEqual(self.state.pots[0]["stage"], 3)


if __name__ == "__main__":
    unittest.main()
