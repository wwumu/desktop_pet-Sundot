"""Focused V2 progression, hand-authored maps and record recovery checks."""
import os
import json
import tempfile
import unittest
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication
from state import GameState, CURATED_IDS, MEMORIES, VERSION
from pathgame import CURATED, PathGameWindow, make_curated, Run, optimal_route
from catchgame import CatchRound, CATCH_Y, Falling, LEVELS

class V2Progress(unittest.TestCase):
    def test_each_curated_map_bfs_goal_and_unique_one_time_progress(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as td:
            path = Path(td) / "save.json"
            state = GameState(path)
            self.assertEqual(set(CURATED_IDS), set(CURATED))
            for cid in CURATED:
                board = make_curated(cid)
                trace = optimal_route(board, perfect=False)
                run = Run(board)
                self.assertEqual(len(trace)-1, board.optimal_steps)
                self.assertLessEqual(len(trace)-1, board.budget)
                for tile in trace[1:]:
                    self.assertTrue(run.can_step(tile), (cid,tile))
                    run.step(tile)
                self.assertTrue(run.won)
                self.assertGreaterEqual(run.collected, board.required_seeds)
                self.assertEqual(run.result()["tier"],3)
                state.award_game("path", run.result())
                before = len(state.data["claimed"])
                state.award_game("path", run.result())
                self.assertEqual(len(state.data["claimed"]), before)
            saved = GameState(path)
            self.assertEqual(len(saved.data["curated_wins"]),6)
            self.assertIn("curated_album",saved.data["badges"])
            self.assertIn("trail_collection",saved.data["memories"])

    def test_album_migrates_only_provable_records_and_catch_awards(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as td:
            path = Path(td)/"save.json"
            path.write_text(json.dumps({"version":1,"blooms":["sunflower","daisy","violet"],"journal":{"trail":"2025-01-01","wind_win":"2025-02-01","bed_ball":"2025-03-01"},"badges":["all_seeds","wind_dancer"],"settings":{"quiet":True}}), encoding="utf-8")
            state=GameState(path)
            self.assertTrue(state.settings["quiet"])
            self.assertEqual(state.data["version"],VERSION)
            self.assertTrue({"first_bloom","three_blooms","trail_first","path_perfect","wind_first","bed_ball"}.issubset(state.data["memories"]))
            self.assertNotIn("wind_combo",state.data["memories"])
            self.assertNotIn("trail_collection",state.data["memories"])
            for i,(level,combo,gold,hazards,goal,mem) in enumerate((
                ("breeze",8,0,1,"combo","wind_combo"),
                ("gust",0,5,1,"gold","wind_gold"),
                ("whirl",0,0,0,"clean","wind_clean"))):
                result=dict(difficulty=level,score=100,best_combo=combo,gold_count=gold,hazard_count=hazards,challenge_id=f"v2-{i}")
                state.award_game("catch",result|{"won":False})
                self.assertNotIn(goal,state.data["catch_achievements"])
                state.award_game("catch",result|{"won":True})
                state.award_game("catch",result|{"won":True})
                self.assertIn(goal,state.data["catch_achievements"])
                self.assertIn(mem,state.data["memories"])
                self.assertEqual(state.data["badges"].count("catch_"+goal),1)
            self.assertEqual(set(GameState(path).data["catch_achievements"]),{"combo","gold","clean"})
            self.assertGreaterEqual(len(MEMORIES),8)

    def test_catch_hazard_is_measured_and_clean_requires_win(self):
        r=CatchRound("whirl",seed=1)
        r.next_spawn=1000
        r.score=LEVELS["whirl"].goal
        r.items.append(Falling("leaf",r.x,CATCH_Y-1,120.,0.,1.,10.))
        r.advance(.02)
        self.assertEqual(r.hazard_count,1)
        r.elapsed=r.level.seconds
        self.assertFalse(r.challenge_achieved)
        clean=CatchRound("whirl",seed=1)
        clean.elapsed=clean.level.seconds
        self.assertFalse(clean.challenge_achieved)
        clean.score=clean.level.goal
        self.assertTrue(clean.challenge_achieved)

    def test_curated_history_reloads_ghost_and_last_selection(self):
        app=QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as td:
            path=Path(td)/"history.json"
            window=PathGameWindow(lambda r:None,history_path=path)
            self.assertTrue(window._activate_code("C-04"))
            board=window.run.board
            self.assertEqual(board.curated_id,"trail-04")
            route=optimal_route(board,perfect=False)
            for tile in route[1:]:
                window._step(tile)
            window.close()
            restored=PathGameWindow(lambda r:None,history_path=path)
            self.assertEqual(restored.run.board.challenge_id,board.challenge_id)
            self.assertTrue(restored._ghost_button.isEnabled())
            restored._show_ghost(True)
            self.assertEqual(restored.board_view.ghost,route)
            restored.close()

if __name__=="__main__":
    unittest.main()
