"""V4.4 persistence and timing regressions; synthetic/temporary data only."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication
from daily_life import DailyLife
from main import SundotApp
import state
from state import GameState


class Reliability(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / "save.json"
        self.backup = self.root / "save.json.bak"

    def test_structurally_invalid_primary_never_replaces_valid_backup(self):
        s = GameState(self.path)
        s.life["coins"] = 777
        self.assertTrue(s.save())
        good = self.backup.read_bytes()
        damaged_current = json.loads(good)
        damaged_current["life"] = {}
        for damaged in (b"{}", json.dumps(damaged_current).encode()):
            with self.subTest(raw=damaged[:48]):
                self.path.write_bytes(damaged)
                recovered = GameState(self.path)
                self.assertTrue(recovered.recovered)
                self.assertEqual(recovered.life["coins"], 777)
                self.assertTrue(recovered.save())
                self.assertEqual(self.backup.read_bytes(), good)
                self.assertEqual(GameState(self.path).life["coins"], 777)
        self.path.write_bytes(b"{}")
        self.backup.write_bytes(b"{broken")
        temporary = GameState(self.path)
        self.assertFalse(temporary.save())
        self.assertEqual(self.path.read_bytes(), b"{}")
        self.assertEqual(self.backup.read_bytes(), b"{broken")

    def test_future_primary_or_backup_are_not_replaced(self):
        newer = b'{"version":999,"unknown":{"do_not_remove":true}}'
        for future_is_primary in (True, False):
            with self.subTest(future_is_primary=future_is_primary):
                self.backup.unlink(missing_ok=True)
                self.path.unlink(missing_ok=True)
                s = GameState(self.path)
                s.life["coins"] = 333
                self.assertTrue(s.save())
                future = self.path if future_is_primary else self.backup
                future.write_bytes(newer)
                files = self.path.read_bytes(), self.backup.read_bytes()
                for _ in range(2):
                    restored = GameState(self.path)
                    self.assertEqual(restored.life["coins"], 333)
                    self.assertFalse(restored.save())
                    self.assertEqual((self.path.read_bytes(), self.backup.read_bytes()), files)

    def test_primary_read_failure_is_not_a_missing_new_file(self):
        s = GameState(self.path)
        self.assertTrue(s.save())
        files = self.path.read_bytes(), self.backup.read_bytes()
        read = Path.read_text

        def fail_primary(path, *args, **kwargs):
            if path == self.path:
                raise PermissionError
            return read(path, *args, **kwargs)

        with patch.object(Path, "read_text", fail_primary):
            self.assertFalse(GameState(self.path).save())
        self.assertEqual((self.path.read_bytes(), self.backup.read_bytes()), files)

    def test_initial_backup_failure_does_not_undo_committed_purchase(self):
        s = GameState(self.path)
        atomic = state._atomic_text

        def fail_backup(path, text):
            if path == self.backup:
                raise PermissionError
            atomic(path, text)

        with patch("state._atomic_text", fail_backup):
            result = s.buy_food("cookie")
        self.assertTrue(result["ok"])
        self.assertTrue(s.last_save_result.primary_committed)
        self.assertFalse(s.last_save_result.backup_ok)
        self.assertFalse(self.backup.exists())
        restored = GameState(self.path)
        self.assertEqual((restored.life["coins"], restored.life["foods"]["cookie"]), (18, 5))

    def test_failed_due_job_rolls_back_and_settles_once_on_retry(self):
        s = GameState(self.path)
        when = 1_700_000_000.0
        self.assertTrue(s.begin_activity("shop", now=when)["ok"])
        identity = s.activity_identity()
        with patch("state._atomic_text", side_effect=PermissionError):
            failure = s.life_tick(now=when+310)
        self.assertEqual(failure["event"], "life_save_failed")
        self.assertFalse(failure["ok"])
        self.assertIsNone(failure.get("receipt_id"))
        self.assertEqual(s.life["coins"], 20)
        self.assertEqual(s.activity_identity(), identity)
        self.assertEqual(s.pending_journal(), ())
        self.assertIsNone(s.life_tick(now=when+325))
        success = s.life_tick(now=when+340)
        self.assertEqual(success["receipt_id"], identity)
        self.assertEqual(s.life["coins"], 27)
        self.assertIsNone(s.life_tick(now=when+355))
        self.assertEqual(GameState(self.path).life["coins"], 27)

    def test_overdue_job_stays_committed_if_next_start_fails(self):
        s = GameState(self.path)
        when = 1_700_000_000.0
        self.assertTrue(s.begin_activity("read", now=when)["ok"])
        first = s.activity_identity()
        atomic = state._atomic_text
        main_writes = 0

        def fail_second_write(path, text):
            nonlocal main_writes
            if path == self.path:
                main_writes += 1
                if main_writes == 2:
                    raise PermissionError
            atomic(path, text)

        with patch("state._atomic_text", fail_second_write):
            failure = s.begin_activity("shop", now=when+100)
        self.assertFalse(failure["ok"])
        self.assertEqual(failure["settled_activity"]["receipt_id"], first)
        self.assertIsNone(s.life["activity"])
        self.assertEqual(s.life["coins"], 22)
        disk = GameState(self.path)
        self.assertIsNone(disk.life["activity"])
        self.assertEqual(disk.life["coins"], 22)
        self.assertEqual(disk.pending_journal()[0]["id"], first)

    def test_wall_rollback_keeps_meal_cooldown_and_job_remaining(self):
        wall, mono = [1_700_000_000.0], [100.0]
        with patch("state.time.time", side_effect=lambda: wall[0]), \
                patch("state.time.monotonic", side_effect=lambda: mono[0]):
            s = GameState(self.path)
            s.life["fullness"] = 30.0
            self.assertTrue(s.begin_activity("shop")["ok"])
            identity = s.activity_identity()
            self.assertTrue(s.feed_food("cookie")["ok"])
            wall[0] -= 3590 # 10s passed while wall was moved 1h backward
            mono[0] += 10
            self.assertFalse(s.feed_food("cookie")["ok"])
            self.assertEqual(s.life["activity"]["ends_at"]-wall[0], 290.0)
            self.assertEqual(s.activity_identity(), identity)
            wall[0] += 46
            mono[0] += 46
            self.assertTrue(s.feed_food("cookie")["ok"])
            reopened = GameState(self.path)
            self.assertEqual(reopened.activity_identity(), identity)
            self.assertEqual(reopened.life["activity"]["ends_at"]-wall[0], 244.0)
            wall[0] += 400 # large forward/resume still completes one time
            s.life_tick(online=False)
            self.assertIsNone(s.life_tick(online=False))
            self.assertEqual(s.life["coins"], 27)

    def test_nested_auto_meal_keeps_tick_sample_for_small_wall_rewind(self):
        wall, mono = [1_700_000_000.0], [100.0]
        with patch("state.time.time", side_effect=lambda: wall[0]), \
                patch("state.time.monotonic", side_effect=lambda: mono[0]):
            s = GameState(self.path)
            s.life["fullness"] = 30.
            self.assertEqual(s.life_tick()["event"], "auto_eat")
            first = s.life["last_ate"]
            wall[0] += 10
            mono[0] += 15
            self.assertIsNone(s.life_tick())
            self.assertEqual(s.life["last_ate"], first-5)
            self.assertEqual(s.life["foods"]["cookie"], 3)

    def test_sidecar_deep_json_and_failed_clear_preserve_original(self):
        path = self.root / "daily-life.json"
        huge = b"["*2000+b"0"+b"]"*2000
        path.write_bytes(huge)
        blocked = DailyLife(path)
        self.assertFalse(blocked.clear_memories())
        blocked.record_fact("pet", "ears")
        self.assertEqual(path.read_bytes(), huge)
        path.unlink()
        daily = DailyLife(path)
        daily.record_fact("pet", "ears")
        daily.record_player("read")
        memories, raw = daily.recent_memories(), path.read_bytes()
        self.assertTrue(memories)
        with patch("daily_life.os.replace", side_effect=PermissionError):
            self.assertFalse(daily.clear_memories())
            self.assertFalse(daily.reset_habits())
        self.assertEqual(daily.recent_memories(), memories)
        self.assertEqual(path.read_bytes(), raw)
        self.assertTrue(daily.clear_memories())
        self.assertEqual(DailyLife(path).recent_memories(), [])

    def test_forced_random_sleep_does_not_permanently_prevent_work(self):
        s = GameState(self.path)
        when = 1_700_000_000.0
        s.life["coins"], s.life["fullness"] = 1, 35.
        s.life["foods"] = dict.fromkeys(s.life["foods"], 0)
        s.life["request_stage"] = 2
        s.life["ambient_due"] = when
        with patch("state.random.choice", side_effect=lambda rows: next(r for r in rows if r[0] == "sleep")):
            result = s.life_tick(now=when, economy_allowed=True)
        self.assertEqual((result["event"], result["animation"]), ("ambient", "sleep"))
        self.assertIsNone(s.life_tick(now=when+15, economy_allowed=True))
        s.sync_sleeping(False)
        result = s.life_tick(now=when+30, economy_allowed=True)
        self.assertEqual(result["event"], "activity_start")


class ReliabilityQt(unittest.TestCase):
    def test_committed_journal_replay_through_real_controller(self):
        qt = QApplication.instance() or QApplication([])
        qt.setQuitOnLastWindowClosed(False)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app = SundotApp(qt, root, use_tray=False)
            self.addCleanup(self._shutdown, qt, app)
            app.life_timer.stop()
            s = app.state
            initial = s.life["foods"]["cookie"]
            self.assertTrue(s.save())
            with patch("state._atomic_text", side_effect=PermissionError):
                failed = app.life_action("feed_food", "cookie")
            self.assertFalse(failed["ok"])
            self.assertEqual(s.life["foods"]["cookie"], initial)
            self.assertEqual(app.journal.page(app.journal.today()), ())
            self.assertFalse(s.pending_journal())

            replace = os.replace
            def fail_journal(src, dst):
                if Path(dst).name == "daily-journal.json":
                    raise PermissionError
                return replace(src, dst)

            with patch("daily_journal.os.replace", fail_journal):
                receipt = app.life_action("feed_food", "cookie")
            self.assertTrue(receipt["ok"])
            self.assertEqual(s.life["foods"]["cookie"], initial-1)
            self.assertEqual(app.journal.page(app.journal.today()), ())
            self.assertEqual(GameState(s.path).pending_journal()[0]["id"], receipt["receipt_id"])
            # Load the committed disk pair without shutting down/repairing
            # the source controller first: the journal event is recovered.
            recovered = SundotApp(qt, root, use_tray=False)
            self.addCleanup(self._shutdown, qt, recovered)
            recovered.life_timer.stop()
            day = recovered.journal.today()
            self.assertEqual(sum(r.count for r in recovered.journal.page(day) if r.kind=="food"), 1)
            self.assertFalse(recovered.state.pending_journal())
            # Simulate another crash before the pending receipt was removed
            # from the primary: the same disk receipt must not duplicate.
            replayed = SundotApp(qt, root, use_tray=False)
            self.addCleanup(self._shutdown, qt, replayed)
            replayed.life_timer.stop()
            self.assertEqual(sum(r.count for r in replayed.journal.page(day) if r.kind=="food"), 1)
            self.assertFalse(replayed.state.pending_journal())
            self.doCleanups()

    @staticmethod
    def _shutdown(qt, app):
        app.shutdown()
        try:
            qt.aboutToQuit.disconnect(app.shutdown)
        except (RuntimeError, TypeError):
            pass
        qt.processEvents()


if __name__ == "__main__":
    unittest.main()
