"""Bounded local diary of completed virtual game events; never chat or telemetry.

GameState/receipt owners call record only after a real successful completion.
The journal owns no game inventory, affection, weather or chat authority.
"""
from __future__ import annotations

from base64 import urlsafe_b64encode
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from hashlib import blake2b
import json
import math
import os
from pathlib import Path
import re
import tempfile
import time
from typing import Callable

SCHEMA = 1
MAX_FILE_BYTES = 96 * 1024
MAX_DAYS = 60
MAX_DAILY_ITEMS = 5
MAX_COUNT = 9
MAX_SEEN = 3456

EVENT_LABELS = {
    "activity": {"read": "绘本阅读", "garden": "照料花圃", "nap": "午间小憩", "shop": "小花店值班"},
    "food": {"cookie": "普通饼干", "seed": "向日葵籽", "cake": "蜂蜜蛋糕"},
    "flower": {"sunflower": "向日葵", "daisy": "奶油雏菊", "violet": "紫罗兰",
               "poppy": "晚霞罂粟", "bluebell": "铃兰蓝风铃", "moonflower": "月光花"},
    "visitor": {"sparrow": "小麻雀", "bee": "蜜蜂", "ladybug": "瓢虫",
                "butterfly": "蝴蝶", "moth": "飞蛾", "frog": "小蛙"},
    "toy": {"ball": "小球", "paper_butterfly": "纸蝴蝶"},
    "behavior": {"read": "翻了几页书", "garden": "在庭院照料花草", "tea": "喝了一杯茶",
                 "diary": "写了点日记", "play": "玩了一会儿", "groom": "梳了梳头发",
                 "groom_tail": "认真理了理尾巴", "roly_poly": "玩了会儿不倒翁",
                 "fold_paper": "折了点纸", "mirror": "照了照镜子", "observe": "观察了一会儿",
                 "stretch": "伸了个懒腰"},
}
# Player/game receipts take precedence over autonomous animation completions.
# When a day is full, a more meaningful new event may replace the earliest
# lower-priority row, rather than letting morning animations crowd out play.
_PRIORITY = {"behavior": 0, "food": 2, "activity": 3, "flower": 3, "visitor": 2, "toy": 3}
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}\Z")
_HASH = re.compile(r"[A-Za-z0-9_-]{16}\Z")


@dataclass(frozen=True, slots=True)
class JournalEntry:
    kind: str
    item: str
    count: int

    def text(self) -> str:
        label = EVENT_LABELS[self.kind][self.item]
        base = {
            "activity": f"完成了「{label}」。",
            "food": f"吃到了{label}。",
            "flower": f"庭院图鉴里新增了{label}的记录。",
            "visitor": f"遇到了来串门的{label}。",
            "toy": f"玩完了一轮{label}。",
            "behavior": f"{label}。",
        }[self.kind]
        if self.count == 1:
            return base
        count = f"至少 {MAX_COUNT} 次" if self.count == MAX_COUNT else f"{self.count} 次"
        return f"{base}（今天 {count}）"


def render_diary(day: str, entries: tuple[JournalEntry, ...]) -> str:
    """Stable first-person prose from real enum facts, no inferred chronology.

    Group related entries to avoid a repetitive sentence-per-event list. The
    date only seeds harmless framing phrases; all action clauses come directly
    from completed records. Nothing is generated or persisted in the background.
    """
    if not entries or _date(day) is None:
        return ""
    numbers = ("零", "一", "两", "三", "四", "五", "六", "七", "八", "九")
    grouped = {}
    valid_count = 0
    for entry in entries[:MAX_DAILY_ITEMS]:
        if not isinstance(entry, JournalEntry) or not _valid_pair(entry.kind, entry.item) or type(entry.count) is not int or not 1 <= entry.count <= MAX_COUNT:
            continue
        label = EVENT_LABELS[entry.kind][entry.item]
        if entry.kind == "toy":
            amount = numbers[entry.count]
            label = f"{'至少' if entry.count == MAX_COUNT else ''}{amount}轮{label}小游戏"
        elif entry.count > 1:
            amount = numbers[entry.count]
            label += f"（{'至少' if entry.count == MAX_COUNT else ''}{amount}次）"
        grouped.setdefault(entry.kind, []).append(label)
        valid_count += 1
    if not grouped:
        return ""
    clauses = []
    for kind, labels in grouped.items():
        items = "、".join(labels)
        clause = {
            "activity": "完成了" + items,
            "food": "吃到了" + items,
            "flower": "给庭院图鉴添了" + items + "的记录",
            "visitor": "遇见了来串门的" + items,
            "toy": "玩完了" + items,
            "behavior": items,
        }[kind]
        clauses.append(clause)
    # Stable across process restarts and unchanged page data, unlike hash().
    variant = blake2b(day.encode("ascii"), digest_size=2).digest()[0]
    openings = (
        "今天想把几件小事留在这一页。",
        "翻开日记，写下今天的小日常。",
        "给今天添上几笔小小的记录。",
        "今天的日记，就从这些小事写起。",
    )
    single_openings = ("今天给自己留个小记号。", "今天的小日常，想记下来。")
    ending = (
        "就把这些小事收好吧。",
        "今天这一页，先写到这里。",
        "写完啦，喵。",
        "给今天的日记画个小小的句号。",
    )
    opener = (single_openings[variant % len(single_openings)] if valid_count == 1
              else openings[variant % len(openings)])
    sentences = []
    # Storage order is only display order; never claim mornings, causality,
    # who gave a treat or any precise chronology which was not recorded.
    for i in range(0, len(clauses), 2):
        sentence = "我" + clauses[i]
        if i+1 < len(clauses):
            sentence += ("，也" if (i//2 + variant) % 2 else "，还") + clauses[i+1]
        sentences.append(sentence + "。")
    return opener + "".join(sentences) + ending[(variant//4) % len(ending)]


def _valid_pair(kind: object, item: object) -> bool:
    return isinstance(kind, str) and kind in EVENT_LABELS and isinstance(item, str) and item in EVENT_LABELS[kind]


def _date(value: object) -> date | None:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return None
    try:
        d = date.fromisoformat(value)
        return d if 2000 <= d.year <= 2100 else None
    except ValueError:
        return None


def _day_of(when: object) -> str | None:
    if type(when) not in (int, float):
        return None
    try:
        if not math.isfinite(when):
            return None
        civil = datetime.fromtimestamp(when).date()
        return civil.isoformat() if 2000 <= civil.year <= 2100 else None
    except (ValueError, OverflowError, OSError):
        return None


def _empty(enabled=True):
    return {"schema": SCHEMA, "enabled": bool(enabled), "pages": {}, "seen": []}


def _unique_object(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("duplicate key")
        out[key] = value
    return out


def _clean(raw):
    """Strict schema, bounded structural parse; malformed files are preserved."""
    if type(raw) is not dict or type(raw.get("schema")) is not int or raw["schema"] != SCHEMA:
        raise ValueError("schema")
    if set(raw) != {"schema", "enabled", "pages", "seen"} or type(raw["enabled"]) is not bool:
        raise ValueError("shape")
    pages, seen = raw["pages"], raw["seen"]
    if type(pages) is not dict or len(pages) > MAX_DAYS or type(seen) is not list or len(seen) > MAX_SEEN:
        raise ValueError("bounds")
    result = _empty(raw["enabled"])
    for day, rows in pages.items():
        if _date(day) is None or type(rows) is not list or not 1 <= len(rows) <= MAX_DAILY_ITEMS:
            raise ValueError("page")
        unique = set()
        clean_rows = []
        for row in rows:
            if type(row) is not dict or set(row) != {"kind", "item", "count"}:
                raise ValueError("row")
            kind, item, count = row["kind"], row["item"], row["count"]
            if not _valid_pair(kind, item) or type(count) is not int or not 1 <= count <= MAX_COUNT:
                raise ValueError("entry")
            pair = kind, item
            if pair in unique:
                raise ValueError("duplicate row")
            unique.add(pair)
            clean_rows.append({"kind": kind, "item": item, "count": count})
        result["pages"][day] = clean_rows
    if any(not isinstance(value, str) or not _HASH.fullmatch(value) for value in seen) or len(set(seen)) != len(seen):
        raise ValueError("seen")
    result["seen"] = list(seen)
    return result


class DailyJournal:
    """Day pages contain fixed IDs and bounded counts, not raw timestamps/text.

    Source event tokens are hashed for persisted short deduplication only.
    No writes occur at construction. Clear pages retains bounded non-text
    dedupe fingerprints so already completed receipts do not reappear.
    """
    def __init__(self, data_root: Path | str, *, wall: Callable[[], float] = time.time):
        self.path = Path(data_root) / "daily-journal.json"
        self.wall = wall
        self._data = _empty()
        self.last_error = ""
        self.load_error = ""
        self._blocked = False
        try:
            if self.path.exists():
                with self.path.open("rb") as src:
                    content = src.read(MAX_FILE_BYTES + 1)
                if not content or len(content) > MAX_FILE_BYTES:
                    raise ValueError("length")
                self._data = _clean(json.loads(content.decode("utf-8"),
                                               object_pairs_hook=_unique_object))
        except (OSError, ValueError, UnicodeError, RecursionError):
            self._blocked = True
            self._data = _empty(False)
            self.load_error = self.last_error = "日记档案损坏、过大或版本不兼容，已暂停记录；原文件未改动。"

    @property
    def enabled(self) -> bool:
        return bool(self._data["enabled"]) and not self._blocked

    @property
    def has_records(self) -> bool:
        """Includes retained-on-disk pages outside the current date window."""
        return bool(self._data["pages"])

    def today(self) -> str:
        return _day_of(self.wall()) or datetime.now().date().isoformat()

    def _clone(self):
        return {"schema": SCHEMA, "enabled": self._data["enabled"],
                "pages": {day: [dict(row) for row in rows] for day, rows in self._data["pages"].items()},
                "seen": list(self._data["seen"])}

    def _commit(self, candidate, *, overwrite_bad=False):
        self.last_error = ""
        if self._blocked and not overwrite_bad:
            self.last_error = self.load_error
            return False
        scratch = None
        try:
            clean = _clean(candidate)
            encoded = json.dumps(clean, ensure_ascii=True, separators=(",", ":"), sort_keys=True).encode("utf-8")
            if len(encoded) > MAX_FILE_BYTES:
                raise ValueError("bounded")
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(mode="wb", dir=self.path.parent,
                                             prefix=".journal-", suffix=".tmp", delete=False) as tmp:
                scratch = Path(tmp.name)
                tmp.write(encoded)
                tmp.flush()
                os.fsync(tmp.fileno())
            os.replace(scratch, self.path)
            scratch = None
        except (OSError, ValueError, UnicodeError, RecursionError):
            self.last_error = "未能保存日记，本次变化未确认。请检查本地文件后重试。"
            return False
        finally:
            if scratch is not None:
                try:
                    scratch.unlink(missing_ok=True)
                except OSError:
                    pass
        self._data = clean
        self._blocked = False
        self.load_error = ""
        return True

    def _trim(self, pages, today):
        # Do not discard newer pages if Windows local time is moved backwards.
        # Filter to a rolling civil-date span ending at newest known day.
        known = [_date(key) for key in pages]
        now = _date(today)
        newest = max([d for d in known + [now] if d is not None])
        cutoff = newest - timedelta(days=MAX_DAYS - 1)
        return {key: pages[key] for key in sorted(pages) if _date(key) >= cutoff}

    def dates(self) -> tuple[str, ...]:
        pages = self._trim(self._data["pages"], self.today()) if self._data["pages"] else {}
        return tuple(sorted(pages, reverse=True))

    def page(self, day: str) -> tuple[JournalEntry, ...]:
        if day not in self.dates():
            return ()
        return tuple(JournalEntry(**row) for row in self._data["pages"].get(day, ()))

    def diary(self, day: str) -> str:
        """Human-readable page, derived on demand without altering the data."""
        return render_diary(day, self.page(day))

    def set_enabled(self, enabled: bool) -> bool:
        self.last_error = ""
        if type(enabled) is not bool or self._blocked:
            self.last_error = self.load_error or "日记开关无效。"
            return False
        if enabled == self.enabled:
            return False
        candidate = self._clone()
        candidate["enabled"] = enabled
        return self._commit(candidate)

    def record(self, kind: str, item: str, event_id: str, *, count: int = 1,
               when: float | None = None) -> bool:
        """After actual completion, add/merge one event. False on no change."""
        self.last_error = ""
        if not self.enabled:
            return False
        if not _valid_pair(kind, item) or not isinstance(event_id, str) or not _TOKEN.fullmatch(event_id):
            return False
        if type(count) is not int or not 1 <= count <= MAX_COUNT:
            return False
        now = self.wall()
        today = _day_of(now)
        day = _day_of(now if when is None else when)
        if day is None or today is None:
            return False
        token = urlsafe_b64encode(blake2b(event_id.encode("ascii"), digest_size=12).digest()).decode("ascii")
        if token in self._data["seen"]:
            return False
        candidate = self._clone()
        pages = self._trim(candidate["pages"], today)
        # A late event outside the retained window must not create an old page.
        latest = max([day, today, *pages])
        if _date(day) < _date(latest) - timedelta(days=MAX_DAYS-1):
            return False
        rows = pages.setdefault(day, [])
        match = next((row for row in rows if row["kind"] == kind and row["item"] == item), None)
        if match:
            if match["count"] >= MAX_COUNT:
                return False
            match["count"] = min(MAX_COUNT, match["count"] + count)
        else:
            if len(rows) == MAX_DAILY_ITEMS:
                lowest = min(range(len(rows)), key=lambda i: _PRIORITY[rows[i]["kind"]])
                if _PRIORITY[kind] <= _PRIORITY[rows[lowest]["kind"]]:
                    return False
                rows.pop(lowest)
            rows.append({"kind": kind, "item": item, "count": count})
        candidate["pages"] = self._trim(pages, today)
        candidate["seen"] = (candidate["seen"] + [token])[-MAX_SEEN:]
        return self._commit(candidate)

    def delete_page(self, day: str) -> bool:
        self.last_error = ""
        if _date(day) is None or day not in self._data["pages"]:
            return False
        candidate = self._clone()
        del candidate["pages"][day]
        return self._commit(candidate)

    def clear_all(self) -> bool:
        """Explicit user clear. No GameState or chat-memory changes."""
        self.last_error = ""
        if self._blocked:
            # Only explicit clear is allowed to replace an unrecognized file.
            return self._commit(_empty(False), overwrite_bad=True)
        if not self._data["pages"]:
            return False
        candidate = self._clone()
        candidate["pages"] = {}
        return self._commit(candidate)
