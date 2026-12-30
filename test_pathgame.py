"""Focused model + Qt integration checks for 逐光小径."""
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from pathgame import PathGameWindow, Run, make_board, optimal_route


class PathPuzzleTest(unittest.TestCase):
    def test_generated_challenges_are_stable_and_perfect_is_playable(self):
        for level in ("tutorial", "easy", "normal", "hard"):
            for seed in (0, 1, 12, 808, 0xFDCB216):
                with self.subTest(level=level, seed=seed):
                    board = make_board(level, seed)
                    self.assertEqual(board, make_board(level, seed))
                    self.assertEqual(len(board.seeds), len(set(board.seeds)))
                    run = Run(board)
                    self.assertEqual(run.step(board.goal), "blocked")
                    for pos in optimal_route(board)[1:]:
                        self.assertTrue(run.can_step(pos))
                        run.step(pos)
                    self.assertTrue(run.won)
                    self.assertTrue(run.perfect)
                    self.assertEqual(run.steps, board.optimal_steps)
                    self.assertGreaterEqual(run.left, 1)
                    self.assertEqual(run.result()["tier"], 3)

    def test_undo_restores_seed_and_exhausted_route(self):
        board = make_board("tutorial", 0)
        run = Run(board)
        self.assertEqual(run.step((1, 4)), "seed")
        self.assertEqual(run.collected, 1)
        self.assertTrue(run.undo())
        self.assertEqual((run.collected, run.position, run.left), (0, board.start, board.budget))
        for turn in range(board.budget):
            run.step((0, 3) if turn % 2 == 0 else board.start)
        self.assertTrue(run.exhausted)
        self.assertFalse(run.won)
        self.assertTrue(run.undo())
        self.assertEqual(run.left, 1)
        self.assertFalse(run.exhausted)

    def test_goal_rejects_empty_pockets_without_charging_step(self):
        run = Run(make_board("tutorial", 0))
        for tile in ((0, 3), (0, 2), (0, 1), (1, 1), (2, 1), (2, 0), (3, 0)):
            self.assertEqual(run.step(tile), "step")
        before = run.left
        self.assertEqual(run.step((4, 0)), "empty_goal")
        self.assertEqual(run.left, before)
        self.assertFalse(run.won)


class PathWindowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_keyboard_mouse_undo_win_and_replay_same_id(self):
        reports = []
        window = PathGameWindow(reports.append)
        window.show()
        self.app.processEvents()
        with self.subTest(step="keyboard right picks up a seed"):
            QTest.keyClick(window.board_view, Qt.Key.Key_Right)
            self.assertEqual(window.run.collected, 1)
            self.assertEqual(window.run.steps, 1)
        QTest.keyClick(window.board_view, Qt.Key.Key_Backspace)
        self.assertEqual(window.run.collected, 0)
        self.assertEqual(window.run.steps, 0)
        first = window.run.board.challenge_id
        for tile in optimal_route(window.run.board)[1:]:
            center = window.board_view._cell(tile).center()
            QTest.mouseClick(
                window.board_view,
                Qt.MouseButton.LeftButton,
                pos=QPoint(int(center.x()), int(center.y())),
            )
        self.assertTrue(window.run.perfect)
        self.assertEqual(len(reports), 1)
        self.assertEqual(reports[0]["challenge_id"], first)
        QTest.keyClick(window.board_view, Qt.Key.Key_Right)
        self.assertEqual(len(reports), 1)
        self.assertFalse(window.grab().isNull())
        QTest.mouseClick(window._ghost_button, Qt.MouseButton.LeftButton)
        self.assertTrue(window.board_view.ghost)
        QTest.mouseClick(window._retry, Qt.MouseButton.LeftButton)
        self.assertEqual(window.run.board.challenge_id, first)
        self.assertEqual(window.run.steps, 0)
        self.assertTrue(window.board_view.ghost)
        window.close()

    def test_map_code_and_best_trace_survive_reopen_and_corruption(self):
        with tempfile.TemporaryDirectory(
            dir=Path(__file__).resolve().parent, prefix=".path-history-test-",
        ) as directory:
            path = Path(directory) / "history.json"
            game = PathGameWindow(lambda result: None, history_path=path)
            self.assertTrue(game._activate_code("N-12345678"))
            self.assertFalse(game._activate_code("N-xyz"))
            self.assertEqual(game.run.board.level, "normal")
            self.assertEqual(game.run.board.seed, 0x12345678)
            route = optimal_route(game.run.board)
            for tile in route[1:]:
                game._step(tile)
            self.assertTrue(game.run.perfect)
            first_id = game.run.board.challenge_id
            game.close()
            reopened = PathGameWindow(lambda result: None, history_path=path)
            self.assertEqual(reopened.run.board.challenge_id, first_id)
            self.assertTrue(reopened._ghost_button.isEnabled())
            reopened._show_ghost(True)
            self.assertEqual(reopened.board_view.ghost, route)
            reopened.close()
            path.write_text("{broken json", encoding="utf-8")
            recovered = PathGameWindow(lambda result: None, history_path=path)
            self.assertEqual(recovered.run.board.level, "tutorial")
            self.assertFalse(recovered._ghost_button.isEnabled())
            recovered.close()


if __name__ == "__main__":
    unittest.main()
