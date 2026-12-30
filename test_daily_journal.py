"""Necessary journal tests: temp dirs only; no real saves, API or network."""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
import json
import os
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from daily_journal import (DailyJournal, EVENT_LABELS, MAX_COUNT, MAX_DAILY_ITEMS,
                           MAX_DAYS, MAX_FILE_BYTES, MAX_SEEN, SCHEMA)


def _stamp(day_offset=0, hour=12):
    return (datetime(2026, 12, 30, hour) + timedelta(days=day_offset)).timestamp()


class JournalRules(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.now = _stamp()
        self.journal = DailyJournal(self.root, wall=lambda: self.now)

    def test_default_no_write_pause_and_data_only(self):
        j = self.journal
        self.assertTrue(j.enabled)
        self.assertEqual(j.dates(), ())
        self.assertFalse(j.path.exists())
        self.assertFalse(j.record("chat", "private", "anything"))
        self.assertFalse(j.record("weather", "rain", "weather-guess"))
        self.assertFalse(j.record("status", "idle", "idle-animation"))
        self.assertFalse(j.record("food", "cookie", "raw/path/private"))
        self.assertTrue(j.record("activity", "read", "activity:read:test-unique-457"))
        self.assertFalse(j.record("activity", "read", "activity:read:test-unique-457"))
        self.assertTrue(j.record("food", "cake", "food:receipt-unique"))
        raw = j.path.read_text("utf-8")
        for forbidden in ("test-unique-457", "receipt-unique", "private", "天气", "聊天"):
            self.assertNotIn(forbidden, raw)
        self.assertEqual(len(j.page(j.today())), 2)
        self.assertTrue(j.set_enabled(False))
        paused = j.path.read_bytes()
        self.assertFalse(j.record("toy", "ball", "toy:paused"))
        self.assertEqual(j.path.read_bytes(), paused)
        j = DailyJournal(self.root, wall=lambda: self.now)
        self.assertFalse(j.enabled)
        self.assertEqual(len(j.page(j.today())), 2)
        self.assertTrue(j.set_enabled(True))
        self.assertFalse(j.record("food", "cake", "food:receipt-unique"))
        self.assertTrue(j.record("toy", "ball", "toy:real"))

    def test_daily_cap_priority_count_and_no_empty_pages(self):
        j = self.journal
        for i, name in enumerate(list(EVENT_LABELS["behavior"])[:5]):
            self.assertTrue(j.record("behavior", name, f"episode:{i}"))
        self.assertFalse(j.record("behavior", "stretch", "episode:ignored"))
        self.assertEqual(len(j.page(j.today())), MAX_DAILY_ITEMS)
        self.assertTrue(j.record("toy", "paper_butterfly", "toy:accepted-completed"))
        self.assertTrue(j.record("food", "seed", "food:actual"))
        self.assertIn("toy", [r.kind for r in j.page(j.today())])
        self.assertTrue(j.record("food", "seed", "food:batch", count=8))
        self.assertFalse(j.record("food", "seed", "food:overcap"))
        item = next(r for r in j.page(j.today()) if r.kind == "food")
        self.assertEqual(item.count, MAX_COUNT)
        self.assertIn("至少", item.text())
        self.assertFalse(j.record("toy", "ball", "toy:negative", count=-1))
        self.assertFalse(j.record("toy", "ball", "toy:bool", count=True))
        self.assertFalse(j.record("toy", "ball", "toy:invalid-time", when=float("nan")))
        self.now = _stamp(1)
        self.assertEqual(j.page(j.today()), ())
        self.assertEqual(len(j.dates()), 1)  # Viewing a day never creates a page.

    def test_stable_first_person_diary_from_real_facts_only(self):
        j = self.journal
        day = j.today()
        self.assertEqual(j.diary(day), "")
        for kind, item, token in (("food","cake","food:one"), ("food","cake","food:two"),
                                  ("behavior","tea","episode:tea"), ("visitor","bee","visit:one"),
                                  ("toy","paper_butterfly","toy:one"), ("activity","read","activity:one")):
            self.assertTrue(j.record(kind, item, token))
        prose = j.diary(day)
        for fragment in ("我", "蜂蜜蛋糕", "两次", "喝了一杯茶", "蜜蜂", "纸蝴蝶", "绘本阅读"):
            self.assertIn(fragment, prose)
        for forbidden in ("玩家故意", "离线", "早上", "晚上", "food:one", "编号"):
            self.assertNotIn(forbidden, prose)
        self.assertEqual(prose.count("蜂蜜蛋糕"), 1)
        self.assertEqual(prose.count("纸蝴蝶"), 1)
        saved = j.path.read_bytes()
        self.assertEqual(j.diary(day), prose)
        self.assertEqual(DailyJournal(self.root, wall=lambda: self.now).diary(day), prose)
        self.assertEqual(j.path.read_bytes(), saved)
        self.assertLess(len(prose), 300)
        self.assertTrue(j.record("food","cake","food:three"))
        self.assertIn("三次", j.diary(day))

    def test_midnight_rollback_retention_and_delete_replay(self):
        j = self.journal
        self.now = _stamp(0, 23)
        old = j.today()
        self.assertTrue(j.record("toy", "ball", "toy:one"))
        self.now = _stamp(1, 0)
        new = j.today()
        self.assertNotEqual(old, new)
        self.assertFalse(j.record("toy", "ball", "toy:one"))
        self.assertTrue(j.record("toy", "ball", "toy:two"))
        self.assertEqual(j.dates(), (new, old))
        self.now = _stamp(0, 22)
        self.assertTrue(j.record("food", "cookie", "food:later-with-clock-back"))
        self.assertEqual(j.dates(), (new, old))
        self.assertTrue(j.delete_page(old))
        self.assertFalse(j.record("toy", "ball", "toy:one"))
        self.assertTrue(j.clear_all())
        self.assertEqual(j.dates(), ())
        self.assertFalse(j.record("toy", "ball", "toy:two"))
        self.assertTrue(j.enabled)
        # Retained window uses civil dates, not 24h counters.
        self.now = _stamp(-10)
        self.assertTrue(j.record("activity", "read", "activity:old"))
        self.now = _stamp(49)
        self.assertTrue(j.record("activity", "read", "activity:limit"))
        self.assertEqual(len(j.dates()), 2)
        self.now = _stamp(50)
        self.assertTrue(j.record("activity", "read", "activity:new"))
        self.assertEqual(len(j.dates()), 2)
        self.now = _stamp(-30)
        self.assertFalse(j.record("food", "cake", "food:too-old"))
        self.assertEqual(len(j.dates()),2)
        self.now = _stamp(150)
        self.assertEqual(j.dates(), ())
        self.assertTrue(j.has_records)  # Expired pages can still be explicitly cleared.
        self.assertTrue(j.clear_all())
        self.assertFalse(j.has_records)

    def test_corrupt_oversize_unknown_preserved_until_explicit_clear(self):
        for original in (b"x" * (MAX_FILE_BYTES + 1), b'{"schema":999,"keep":"future"}',
                         b'{"schema":1,"schema":1}', b"{broken"):
            with self.subTest(size=len(original)):
                self.journal.path.write_bytes(original)
                j = DailyJournal(self.root, wall=lambda: self.now)
                self.assertFalse(j.enabled)
                self.assertTrue(j.load_error)
                self.assertFalse(j.record("food", "cookie", "food:real"))
                self.assertFalse(j.set_enabled(True))
                self.assertEqual(j.path.read_bytes(), original)
                self.assertTrue(j.clear_all())  # Explicit reset only.
                self.assertFalse(j.load_error)
                self.assertFalse(j.enabled)

    def test_atomic_write_failure_preserves_previous(self):
        j = self.journal
        self.assertTrue(j.record("flower", "sunflower", "flower:absolute"))
        saved = j.path.read_bytes()
        with patch("daily_journal.os.replace", side_effect=OSError("synthetic failure")):
            self.assertFalse(j.record("visitor", "bee", "visit:retry"))
        self.assertEqual(j.path.read_bytes(), saved)
        self.assertEqual(len(j.page(j.today())), 1)
        self.assertTrue(j.last_error)
        self.assertEqual(list(self.root.glob(".journal-*")), [])
        self.assertTrue(j.record("visitor", "bee", "visit:retry"))

    def test_worst_case_bounded_document(self):
        from base64 import urlsafe_b64encode
        from hashlib import blake2b
        from datetime import date
        j = self.journal
        rows = [{"kind": "behavior", "item": name, "count": MAX_COUNT}
                for name in ("fold_paper", "groom_tail", "roly_poly", "stretch", "observe")]
        pages = {(date(2026, 12, 30) - timedelta(days=i)).isoformat(): [dict(row) for row in rows]
                 for i in range(MAX_DAYS)}
        seen = [urlsafe_b64encode(blake2b(str(i).encode(), digest_size=12).digest()).decode()
                for i in range(MAX_SEEN)]
        self.assertTrue(j._commit({"schema": SCHEMA, "enabled": True, "pages": pages, "seen": seen}))
        self.assertLess(j.path.stat().st_size, MAX_FILE_BYTES)
        fresh = DailyJournal(self.root, wall=lambda: self.now)
        self.assertEqual(len(fresh.dates()), MAX_DAYS)
        self.assertEqual(len(fresh.page(fresh.today())), MAX_DAILY_ITEMS)


class JournalQt(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_actual_window_navigation_toggle_delete_and_independence(self):
        from journal_panel import JournalPanel
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            marker = root / "chat-memory.json"
            marker.write_bytes(b"synthetic-independent-data")
            now = [_stamp()]
            j = DailyJournal(root, wall=lambda: now[0])
            p = JournalPanel(j)
            p.show()
            self.app.processEvents()
            try:
                self.assertTrue(p.empty_label.isVisible())
                self.assertFalse(j.path.exists())
                self.assertTrue(j.record("activity", "nap", "activity:real-nap"))
                p.refresh()
                self.assertTrue(p.diary_label.isVisible())
                self.assertIn("午间小憩", p.diary_label.text())
                self.assertFalse(p.entry_labels[0].isVisible())
                p.detail_button.click()
                self.assertTrue(p.entry_labels[0].isVisible())
                self.assertIn("午间小憩", p.entry_labels[0].text())
                now[0] = _stamp(1)
                self.assertTrue(j.record("toy", "paper_butterfly", "toy:real-butterfly"))
                p.refresh()
                p.date_box.setCurrentIndex(p.date_box.findData(j.today()))
                self.assertIn("纸蝴蝶", p.diary_label.text())
                self.assertIn("纸蝴蝶", p.entry_labels[0].text())
                p.previous_button.click()
                self.assertIn("午间小憩", p.entry_labels[0].text())
                p.enabled_check.click()
                self.assertFalse(j.enabled)
                self.assertFalse(j.record("food", "cake", "food:no"))
                p._confirm = lambda *args: False
                p.delete_button.click()
                self.assertEqual(len(j.dates()), 2)
                p._confirm = lambda *args: True
                p.delete_button.click()
                self.assertEqual(len(j.dates()), 1)
                p.clear_button.click()
                self.assertEqual(j.dates(), ())
                self.assertTrue(p.empty_label.isVisible())
                self.assertEqual(marker.read_bytes(), b"synthetic-independent-data")
            finally:
                p.close()


    def test_compact_window_scrolls_expanded_details(self):
        from journal_panel import JournalPanel
        with tempfile.TemporaryDirectory() as directory:
            j = DailyJournal(directory, wall=_stamp)
            for n, item in enumerate(("read","garden","tea","diary","play")):
                self.assertTrue(j.record("behavior",item,f"episode:{n}"))
            p=JournalPanel(j)
            p.resize(380,430)
            p.show()
            self.app.processEvents()
            try:
                self.assertTrue(p.diary_label.isVisible())
                self.assertFalse(any(label.isVisible() for label in p.entry_labels))
                p.detail_button.click()
                self.app.processEvents()
                bar=p.page_scroll.verticalScrollBar()
                self.assertGreater(bar.maximum(),0)
                bar.setValue(bar.maximum())
                self.assertEqual(bar.value(),bar.maximum())
                self.assertTrue(p.entry_labels[4].isVisible())
                self.assertTrue(p.delete_button.isVisible())
                self.assertTrue(p.enabled_check.isVisible())
            finally:
                p.close()


if __name__ == "__main__":
    unittest.main()
