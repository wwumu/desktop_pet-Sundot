"""Focused test coverage for the catch game; no live save data needed."""
from __future__ import annotations

import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from catchgame import CATCH_Y, CatchGameWindow, CatchRound, Falling, LEVELS
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication


class CatchRules(unittest.TestCase):
    def test_events_change_score_and_combo(self):
        r = CatchRound("breeze", seed=14)
        r.next_spawn = 300
        for kind in ("seed", "seed", "seed", "gold"):
            r.items.append(Falling(kind, r.x, CATCH_Y - 1, 120., 0., 1., 10.))
            r.advance(.02)
        self.assertEqual((r.score, r.combo, r.best_combo), (8, 4, 4))
        r.items.append(Falling("leaf", r.x, CATCH_Y - 1, 120., 0., 1., 10.))
        r.advance(.02)
        self.assertEqual((r.score, r.combo, r.best_combo), (8, 0, 4))
        r.items.append(Falling("stone", r.x, CATCH_Y - 1, 120., 0., 1., 10.))
        r.advance(.02)
        self.assertEqual(r.score, 5)
        self.assertNotEqual(r.challenge_id, CatchRound("breeze", seed=14).challenge_id)

    def test_wind_notice_and_complete_round(self):
        for key, level in LEVELS.items():
            r = CatchRound(key, seed=25)
            r.elapsed = 4.75
            self.assertIn(r.gust_warning(), (-1, 1))
            self.assertEqual(r.wind_at(r.elapsed), 0.)
            self.assertNotEqual(r.wind_at(6.), 0.)
            r.elapsed = level.seconds - .01
            r.score = level.goal
            r.advance(.07)
            self.assertTrue(r.done)
            self.assertTrue(r.result()["won"])
            self.assertEqual(r.result()["difficulty"], key)


class CatchWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def test_personal_best_saved_even_without_win(self):
        with TemporaryDirectory(dir=Path(__file__).resolve().parent) as folder:
            path = Path(folder) / "history.json"
            path.write_text("{broken", encoding="utf-8")
            events = []
            dialog = CatchGameWindow(events.append, history_path=path)
            self.assertEqual(dialog.history, {})
            dialog.round.score = 13
            dialog.round.best_combo = 5
            dialog._finish()
            self.assertFalse(events[0]["won"])
            dialog.close()
            fresh = CatchGameWindow(events.append, history_path=path)
            self.assertEqual(fresh.history["breeze"], {"score": 13, "best_combo": 5})
            fresh.round.score = 11
            fresh.round.best_combo = 7
            fresh._finish()
            fresh.close()
            another = CatchGameWindow(events.append, history_path=path)
            self.assertEqual(another.history["breeze"], {"score": 13, "best_combo": 7})
            another.close()

    def test_window_start_keyboard_pause_and_single_result(self):
        events = []
        dialog = CatchGameWindow(events.append)
        dialog.show()
        self.app.processEvents()
        self.assertEqual(dialog.phase, "ready")
        self.assertFalse(dialog.field.grab().isNull())
        dialog.primary.click()
        self.assertEqual(dialog.phase, "running")
        QTest.keyPress(dialog.field, Qt.Key.Key_Right)
        initial_x = dialog.round.x
        QTest.qWait(80)
        QTest.keyRelease(dialog.field, Qt.Key.Key_Right)
        self.assertGreater(dialog.round.x, initial_x)
        dialog.pause()
        self.assertFalse(dialog.timer.isActive())
        initial_time = dialog.round.elapsed
        QTest.qWait(35)
        self.assertEqual(initial_time, dialog.round.elapsed)
        dialog.primary.click()
        dialog.round.elapsed = dialog.round.level.seconds - .0001
        dialog.round.score = dialog.round.level.goal
        QTest.qWait(50)
        self.assertEqual(dialog.phase, "finished")
        self.assertEqual(len(events), 1)
        self.assertTrue(events[0]["won"])
        QTest.qWait(35)
        self.assertEqual(len(events), 1)
        self.assertFalse(dialog.timer.isActive())
        dialog.close()


if __name__ == "__main__":
    unittest.main()
