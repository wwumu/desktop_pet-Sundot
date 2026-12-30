"""逐光小径 — a small, deterministic route puzzle for Sundot's garden."""

from __future__ import annotations

import json
import os
import re
import tempfile
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from random import Random, SystemRandom
from typing import Callable, Iterable

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import (
    QColor, QImage, QLinearGradient, QKeyEvent, QKeySequence, QMouseEvent, QPainter, QPainterPath, QPen,
)
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QDialog, QHBoxLayout, QInputDialog, QLabel, QPushButton,
    QSizePolicy, QVBoxLayout, QWidget,
)

Pos = tuple[int, int]
DIRECTIONS = ((0, -1), (1, 0), (0, 1), (-1, 0))


@dataclass(frozen=True)
class Level:
    label: str
    subtitle: str
    side: int
    seed_count: int
    rocks: int
    slack: int
    min_route: int
    max_route: int
    salt: int


LEVELS = {
    "tutorial": Level("教学", "先捡一颗种子，再去找花盆。", 5, 2, 5, 3, 0, 20, 0),
    "easy": Level("晨芽", "两颗暖金种子。先看一眼，再迈小猫步。", 5, 2, 5, 2, 9, 14, 0x1397),
    "normal": Level("晴径", "三颗种子，绕路拾取也要算上回程。", 5, 3, 6, 2, 11, 17, 0x71BD),
    "hard": Level("暮影", "四颗种子，日光只够多走一格。", 6, 4, 9, 1, 15, 23, 0xCFA1),
}


@dataclass(frozen=True)
class Board:
    level: str
    seed: int
    side: int
    start: Pos
    goal: Pos
    rocks: frozenset[Pos]
    seeds: tuple[Pos, ...]
    optimal_steps: int
    budget: int
    curated_id: str = ""
    required_seeds: int = 1

    @property
    def challenge_id(self) -> str:
        if self.curated_id:
            return f"path:v2:curated:{self.curated_id}"
        return f"path:v1:{self.level}:{self.seed:08x}"


@dataclass(frozen=True)
class Curated:
    title: str
    level: str
    rows: tuple[str, ...]
    required: int
    slack: int
    hint: str


# Six intentionally designed layouts, not seeded random boards. Goal and budget
# reflect the shortest route satisfying the designated seed count, verified by BFS.
CURATED = {
    "trail-01": Curated("晨露的分岔", "easy",
        ("S...*", ".#.#.", ".....", ".###.", "*...G"),
        1, 1, "只要一颗种子就好，两条路只能挑一条。"),
    "trail-02": Curated("两封花信", "easy",
        ("S.#.*", "..#..", "*....", ".##..", "...#G"),
        2, 2, "两颗都带回家，绕开中央石墙。"),
    "trail-03": Curated("风吹来的选择", "normal",
        ("S#..*", ".#.#.", "*....", "##.#.", "*...G"),
        2, 1, "三颗里挑两颗，试试最短的取舍。"),
    "trail-04": Curated("口袋里的星星", "normal",
        ("*..#G", ".#...", "S.#.*", "...#.", "*...."),
        3, 0, "满篮且没有冗余步数，先计划再出发。"),
    "trail-05": Curated("绕过风铃", "hard",
        ("S...#*", ".##.#.", "*...#.", ".##...", ".*#.#.", "....*G"),
        3, 1, "四颗里带三颗，只有一格可走错的余量。"),
    "trail-06": Curated("黄昏前归家", "hard",
        ("*..#.G", ".#...#", ".#.*..", "S...#.", "##.#.*", "*....."),
        4, 0, "四颗都要，满篮最短路线就是通关目标。"),
}


def _neighbors(pos: Pos, side: int, rocks: frozenset[Pos]) -> Iterable[Pos]:
    for dx, dy in DIRECTIONS:
        x, y = pos[0] + dx, pos[1] + dy
        if 0 <= x < side and 0 <= y < side and (x, y) not in rocks:
            yield (x, y)


def _shortest(
    side: int,
    start: Pos,
    goal: Pos,
    rocks: frozenset[Pos],
    seeds: tuple[Pos, ...],
    *,
    perfect: bool,
    required: int = 1,
) -> tuple[Pos, ...]:
    """Shortest legal winning route, respecting goal as a terminal tile."""
    flags = {pos: 1 << index for index, pos in enumerate(seeds)}
    all_mask = (1 << len(seeds)) - 1
    initial = (start, flags.get(start, 0))
    queue = deque([initial])
    parents: dict[tuple[Pos, int], tuple[Pos, int] | None] = {initial: None}
    while queue:
        current, mask = queue.popleft()
        for dest in _neighbors(current, side, rocks):
            seen = mask | flags.get(dest, 0)
            if dest == goal and (seen.bit_count() < required or (perfect and seen != all_mask)):
                continue
            state = (dest, seen)
            if state in parents:
                continue
            parents[state] = (current, mask)
            if dest == goal:
                reverse: list[Pos] = []
                link: tuple[Pos, int] | None = state
                while link is not None:
                    reverse.append(link[0])
                    link = parents[link]
                return tuple(reversed(reverse))
            queue.append(state)
    return ()


def optimal_route(board: Board, perfect: bool = True) -> tuple[Pos, ...]:
    return _shortest(board.side, board.start, board.goal, board.rocks, board.seeds,
                     perfect=perfect, required=board.required_seeds)


def make_curated(curated_id: str) -> Board:
    spec = CURATED[curated_id]
    side = len(spec.rows)
    items: dict[str, list[Pos]] = {"S": [], "G": [], "#": [], "*": []}
    if any(len(row) != side for row in spec.rows):
        raise ValueError("Non-square curated map")
    for y, row in enumerate(spec.rows):
        for x, mark in enumerate(row):
            if mark in items:
                items[mark].append((x, y))
            elif mark != ".":
                raise ValueError("Unknown curated tile")
    if len(items["S"]) != 1 or len(items["G"]) != 1 or not 1 <= spec.required <= len(items["*"]):
        raise ValueError("Bad curated map markers")
    start, goal, rocks, seeds = items["S"][0], items["G"][0], frozenset(items["#"]), tuple(sorted(items["*"]))
    route = _shortest(side, start, goal, rocks, seeds, perfect=False, required=spec.required)
    if not route:
        raise ValueError("Curated map goal unreachable: " + curated_id)
    steps = len(route) - 1
    return Board(spec.level, int(curated_id[-2:]), side, start, goal, rocks, seeds,
                 steps, steps + spec.slack, curated_id, spec.required)


def _assemble(level: str, seed: int, start: Pos, goal: Pos, rocks, seeds) -> Board:
    spec = LEVELS[level]
    rocks, seeds = frozenset(rocks), tuple(sorted(seeds))
    route = _shortest(spec.side, start, goal, rocks, seeds, perfect=True)
    if not route:
        raise ValueError("Invalid board: goal or seeds unreachable")
    optimal = len(route) - 1
    return Board(level, seed, spec.side, start, goal, rocks, seeds, optimal, optimal + spec.slack)


def _distance(a: Pos, b: Pos) -> int:
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def _fallback(level: str, seed: int) -> Board:
    """Deterministic bounded-work fallback; rotation/reflection preserves reachability."""
    spec = LEVELS[level]
    n = spec.side
    start, goal = (0, n - 1), (n - 1, 0)
    stones = [(1, 1), (2, 2), (3, 3), (1, 3), (3, 1)]
    seeds = [(0, 1), (4, 3), (2, 0), (5, 4)]
    if n == 6:
        stones += [(1, 4), (2, 4), (4, 2), (4, 4)]
    rng = Random(seed ^ 0xE541)
    flip = bool(rng.randrange(2))
    turns = rng.randrange(4)

    def transform(pos: Pos) -> Pos:
        x, y = pos
        if flip:
            x = n - 1 - x
        for _ in range(turns):
            x, y = n - 1 - y, x
        return x, y

    return _assemble(
        level, seed, transform(start), transform(goal), map(transform, stones),
        map(transform, seeds[:spec.seed_count]),
    )


def make_board(level: str, seed: int) -> Board:
    """Create a bounded, stable puzzle from the level and a 32-bit map seed."""
    if level not in LEVELS:
        raise ValueError(f"Unknown puzzle level: {level}")
    seed = int(seed) & 0xFFFFFFFF
    if level == "tutorial":
        return _assemble(
            level, 0, (0, 4), (4, 0),
            {(1, 0), (1, 2), (2, 2), (3, 3), (4, 3)},
            [(1, 4), (3, 1)],
        )
    spec = LEVELS[level]
    rng = Random(seed ^ spec.salt)
    cells = [(x, y) for y in range(spec.side) for x in range(spec.side)]
    edges = [p for p in cells if 0 in p or spec.side - 1 in p]
    for _ in range(280):
        start, goal = rng.sample(edges, 2)
        if _distance(start, goal) < spec.side - 1:
            continue
        interior = [p for p in cells if p != start and p != goal]
        markers = rng.sample(interior, spec.rocks + spec.seed_count)
        rocks = frozenset(markers[:spec.rocks])
        seeds = tuple(sorted(markers[spec.rocks:]))
        route = _shortest(spec.side, start, goal, rocks, seeds, perfect=True)
        steps = len(route) - 1
        if not spec.min_route <= steps <= spec.max_route:
            continue
        ordinary = _shortest(spec.side, start, goal, rocks, seeds, perfect=False)
        # A perfect route should require a meaningful choice, not passively
        # collect all seeds on the obvious path to the flowerpot.
        if not ordinary or steps - (len(ordinary) - 1) < (1 if level == "easy" else 2):
            continue
        turns = sum(
            a[0] != c[0] and a[1] != c[1] for a, _, c in zip(route, route[1:], route[2:])
        )
        if turns < 3:
            continue
        return Board(level, seed, spec.side, start, goal, rocks, seeds, steps, steps + spec.slack)
    return _fallback(level, seed)


class Run:
    """One attempt. Undo rolls back both the position and collected seeds."""

    def __init__(self, board: Board) -> None:
        self.board = board
        self.trace: list[Pos] = [board.start]
        self._masks: list[int] = [0]
        self._flags = {pos: 1 << index for index, pos in enumerate(board.seeds)}

    @property
    def position(self) -> Pos:
        return self.trace[-1]

    @property
    def steps(self) -> int:
        return len(self.trace) - 1

    @property
    def left(self) -> int:
        return self.board.budget - self.steps

    @property
    def collected(self) -> int:
        return self._masks[-1].bit_count()

    @property
    def picked(self) -> frozenset[Pos]:
        return frozenset(p for p, b in self._flags.items() if self._masks[-1] & b)

    @property
    def won(self) -> bool:
        return self.position == self.board.goal

    @property
    def perfect(self) -> bool:
        return self.won and self.collected == len(self.board.seeds)

    @property
    def exhausted(self) -> bool:
        return self.left <= 0 and not self.won

    def can_step(self, dest: Pos) -> bool:
        if self.won or self.exhausted:
            return False
        if dest not in _neighbors(self.position, self.board.side, self.board.rocks):
            return False
        return dest != self.board.goal or self.collected >= self.board.required_seeds

    def step(self, dest: Pos) -> str:
        if not self.can_step(dest):
            return "empty_goal" if dest in _neighbors(
                self.position, self.board.side, self.board.rocks
            ) and dest == self.board.goal and self.collected < self.board.required_seeds else "blocked"
        mask = self._masks[-1] | self._flags.get(dest, 0)
        newly_picked = mask != self._masks[-1]
        self.trace.append(dest)
        self._masks.append(mask)
        if self.won:
            return "win"
        if self.exhausted:
            return "exhausted"
        return "seed" if newly_picked else "step"

    def undo(self) -> bool:
        # Completed rounds are frozen; replaying is a deliberate new attempt.
        if self.won or self.steps == 0:
            return False
        self.trace.pop()
        self._masks.pop()
        return True

    def result(self) -> dict:
        if not self.won:
            raise ValueError("The route has not reached the pot.")
        return {
            "level": self.board.level,
            "seed": self.board.seed,
            "won": True,
            "collected": self.collected,
            "total": len(self.board.seeds),
            "steps": self.steps,
            "budget": self.board.budget,
            "perfect": self.perfect,
            "challenge_id": self.board.challenge_id,
            "optimal_steps": self.board.optimal_steps,
            "tier": ((3 if self.steps == self.board.optimal_steps else 2) if self.board.curated_id
                     else ((3 if self.steps == self.board.optimal_steps else 2) if self.perfect else 1)),
            "curated_id": self.board.curated_id,
            "required_seeds": self.board.required_seeds,
        }


_INK = "#53452e"
_GOLD = "#a76b26"
_SAGE = "#717947"
_CREAM = "#faf3df"

_STYLE = """
QDialog#pathGame { background: #fbf5e8; color: #4c412c; }
QLabel { color: #4c412c; background: transparent; font-size: 13px; }
QLabel#eyebrow { color:#827454; font-size:11px; font-weight:700;  }
QLabel#headline { color:#4b452d; font-size:27px; font-weight:800; }
QLabel#subtitle { color:#716954; font-size:12px; }
QLabel#stat { color:#54452c; background:#fffaf0; border:1px solid #e4dbc5;
             border-radius:11px; padding:7px 9px; font-size:12px; font-weight:700; }
QLabel#notice { color:#5f5938; background:#f0ebd6; border:1px solid #e5ddbc;
               border-radius:11px; padding:8px 10px; font-size:12px; }
QLabel#notice[tone="gold"] { color:#774916; background:#fff0ca; border-color:#f1d99c; }
QLabel#notice[tone="rose"] { color:#773f33; background:#fae9df; border-color:#edccbc; }
QLabel#legend { color:#766a52; font-size:11px; }
QPushButton { color:#514831; background:#fffaf0; border:1px solid #dcd1b7;
              border-radius:9px; padding:7px 10px; font-size:12px; }
QPushButton:hover { background:#f6ead0; border-color:#c5aa70; }
QPushButton:focus { border:2px solid #a98742; padding:6px 9px; }
QPushButton:disabled { background:#f5efe2; border-color:#e8dfcc; color:#988e78; }
QPushButton[role="tab"] { font-weight:700; min-width:40px; padding:6px 8px; }
QPushButton[role="tab"]:checked { background:#e6e9d2; color:#465239; border-color:#a0a47a; }
QPushButton[role="main"] { background:#787c4d; border-color:#666e42; color:#fffbea;
                           font-weight:700; }
QPushButton[role="main"]:hover { background:#686d3f; }
QPushButton[role="main"]:disabled { background:#eeeadd; border-color:#ded8c7;color:#918873; }
QPushButton#ghost:checked { background:#ecebd9; border-color:#b4b293; }
"""


def _color(value: str, alpha: int = 255) -> QColor:
    c = QColor(value)
    c.setAlpha(alpha)
    return c


def _pen(value: str, width: float = 1.0, alpha: int = 255) -> QPen:
    p = QPen(_color(value, alpha))
    p.setWidthF(width)
    p.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return p


def _oval(p: QPainter, x: float, y: float, w: float, h: float, fill: str) -> None:
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(fill))
    p.drawEllipse(QRectF(x, y, w, h))


def _seed_icon(p: QPainter, taken: bool = False) -> None:
    p.save()
    p.translate(50, 51)
    p.rotate(32)
    if not taken:
        _oval(p, -16, -23, 32, 46, "#f6d78a")
    p.setPen(_pen("#a77136", 2.7, 110 if taken else 255))
    p.setBrush(_color("#c78c45", 45 if taken else 245))
    p.drawEllipse(QRectF(-11, -19, 22, 39))
    p.setPen(_pen("#fff2bf", 3.5, 85 if taken else 255))
    p.drawLine(QPointF(-2, -11), QPointF(-1, 12))
    p.restore()
    if not taken:
        _oval(p, 67, 30, 5, 5, "#f6cf6d")
        _oval(p, 31, 66, 4, 4, "#d9af53")


def _rock_icon(p: QPainter) -> None:
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(_color("#59634d", 46))
    p.drawEllipse(QRectF(20, 61, 61, 17))
    path = QPainterPath(QPointF(23, 62))
    path.cubicTo(20, 54, 26, 43, 33, 34)
    path.cubicTo(38, 27, 54, 25, 66, 31)
    path.cubicTo(74, 36, 80, 51, 78, 61)
    path.cubicTo(77, 71, 29, 75, 23, 62)
    p.setBrush(QColor("#a7a48d"))
    p.setPen(_pen("#777b67", 2.5))
    p.drawPath(path)
    p.setPen(_pen("#d3cfb6", 3.2))
    p.drawLine(QPointF(36, 41), QPointF(49, 35))
    p.drawLine(QPointF(49, 35), QPointF(59, 36))
    p.setPen(_pen("#858771", 2))
    p.drawLine(QPointF(62, 61), QPointF(71, 56))
    p.setPen(_pen("#849064", 3))
    p.drawLine(QPointF(20, 71), QPointF(16, 64))
    p.drawLine(QPointF(19, 72), QPointF(13, 71))


def _pot_icon(p: QPainter, full: bool) -> None:
    _oval(p, 23, 72, 54, 9, "#dbcca6")
    path = QPainterPath(QPointF(28, 52))
    path.lineTo(72, 52)
    path.lineTo(66, 73)
    path.quadTo(50, 81, 34, 73)
    path.closeSubpath()
    p.setPen(_pen("#a35b39", 2.8))
    p.setBrush(QColor("#cd855e"))
    p.drawPath(path)
    p.setBrush(QColor("#edaf82"))
    p.drawRoundedRect(QRectF(23, 47, 54, 10), 4, 4)
    if full:
        p.setPen(_pen("#64794a", 4))
        p.drawLine(QPointF(50, 47), QPointF(50, 25))
        p.save()
        p.translate(48, 31)
        p.rotate(-31)
        _oval(p, -16, -7, 18, 10, "#8b9a58")
        p.restore()
        p.save()
        p.translate(53, 36)
        p.rotate(-31)
        _oval(p, -1, -5, 17, 9, "#758850")
        p.restore()
        for angle in range(0, 360, 60):
            p.save()
            p.translate(50, 21)
            p.rotate(angle)
            _oval(p, -5, -15, 10, 14, "#f4c65e")
            p.restore()
        _oval(p, 44, 15, 12, 12, "#aa723b")
    else:
        p.setPen(_pen("#b68b50", 2, 140))
        p.drawLine(QPointF(50, 34), QPointF(50, 26))
        p.drawLine(QPointF(46, 30), QPointF(54, 30))


def _paw(p: QPainter, color: str, alpha: int = 180) -> None:
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(_color(color, alpha))
    p.drawEllipse(QRectF(40, 48, 20, 13))
    for x, y in ((36, 43), (44, 36), (53, 36), (61, 43)):
        p.drawEllipse(QRectF(x, y, 7, 9))


def _cat_emblem(p: QPainter) -> None:
    path = QPainterPath(QPointF(28, 49))
    path.lineTo(27, 31)
    path.quadTo(28, 26, 32, 29)
    path.lineTo(42, 37)
    path.quadTo(52, 33, 60, 37)
    path.lineTo(69, 28)
    path.quadTo(74, 26, 73, 34)
    path.lineTo(73, 50)
    path.cubicTo(83, 75, 22, 79, 28, 49)
    p.setBrush(QColor("#fff7e3"))
    p.setPen(_pen("#a27b4d", 2.7))
    p.drawPath(path)
    _oval(p, 39, 51, 7, 9, "#76533c")
    _oval(p, 56, 51, 7, 9, "#76533c")
    _oval(p, 48, 60, 6, 4, "#b17b61")
    for angle in range(0, 360, 60):
        p.save()
        p.translate(67, 42)
        p.rotate(angle)
        _oval(p, -2.5, -9, 5, 8, "#f1bf4f")
        p.restore()
    _oval(p, 63, 38, 8, 8, "#976135")


class _BoardView(QWidget):
    attempted = Signal(tuple)
    requested_undo = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.run: Run | None = None
        self.ghost: tuple[Pos, ...] = ()
        self.hovered: Pos | None = None
        self._burst_pos: Pos | None = None
        self._burst_phase = 0.0
        self._animation = QVariantAnimation(self)
        self._animation.setDuration(460)
        self._animation.setStartValue(0.0)
        self._animation.setEndValue(1.0)
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._animation.valueChanged.connect(self._flash_frame)
        self._animation.finished.connect(self._finish_flash)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(274, 252)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setAccessibleName("逐光小径棋盘")
        self.setAccessibleDescription("点相邻地砖或用方向键、WASD 移动，避开石头。")
        self._sprite = QImage()
        image = QImage(str(Path(__file__).resolve().parent / "assets" / "spritesheet-extended.png"))
        if image.width() == 1536 and image.height() == 2288:
            self._sprite = image.copy(36, 0, 120, 208)
        self._move = QVariantAnimation(self)
        self._move.setDuration(138)
        self._move.setStartValue(0.0)
        self._move.setEndValue(1.0)
        self._move.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._move.valueChanged.connect(self._move_frame)
        self._move_from = QPointF()
        self._move_to = QPointF()
        self._shown = QPointF()
        self._logical: Pos | None = None
        self._move_phase = 1.0

    def sizeHint(self) -> QSize:
        return QSize(362, 340)

    def _metrics(self) -> tuple[float, float, float, float]:
        n = self.run.board.side if self.run else 5
        size = min(self.width(), self.height()) - 21
        gap = 5.0
        unit = (size - gap * (n - 1)) / n
        return (self.width() - size) / 2, (self.height() - size) / 2, unit, gap

    def _cell(self, pos: Pos) -> QRectF:
        ox, oy, unit, gap = self._metrics()
        return QRectF(ox + pos[0] * (unit + gap), oy + pos[1] * (unit + gap), unit, unit)

    def _pos_at(self, point: QPointF) -> Pos | None:
        if not self.run:
            return None
        ox, oy, unit, gap = self._metrics()
        x, y = point.x() - ox, point.y() - oy
        if x < 0 or y < 0:
            return None
        c, r = int(x / (unit + gap)), int(y / (unit + gap))
        if c < self.run.board.side and r < self.run.board.side and self._cell((c, r)).contains(point):
            return (c, r)
        return None

    def set_run(self, run: Run) -> None:
        self._animation.stop()
        self._move.stop()
        self._burst_pos = None
        self.hovered = None
        self.run = run
        self._logical = run.position
        self._shown = QPointF(*run.position)
        self._move_from = QPointF(self._shown)
        self._move_to = QPointF(self._shown)
        self._move_phase = 1.0
        self.ghost = ()
        self.update()

    def sync_position(self) -> None:
        if self.run is None or self._logical == self.run.position:
            return
        self._move.stop()
        self._move_from = QPointF(self._shown)
        self._move_to = QPointF(*self.run.position)
        self._logical = self.run.position
        self._move_phase = 0.0
        self._move.start()

    def _move_frame(self, value) -> None:
        self._move_phase = float(value)
        self._shown = self._move_from + (self._move_to - self._move_from) * self._move_phase
        self.update()

    def flash_at(self, pos: Pos) -> None:
        self._animation.stop()
        self._burst_pos = pos
        self._burst_phase = 0.0
        self._animation.start()

    def _flash_frame(self, value) -> None:
        self._burst_phase = float(value)
        self.update()

    def _finish_flash(self) -> None:
        self._burst_pos = None
        self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        self.hovered = self._pos_at(event.position())
        is_move = self.run and self.hovered is not None and self.run.can_step(self.hovered)
        self.setCursor(Qt.CursorShape.PointingHandCursor if is_move else Qt.CursorShape.ArrowCursor)
        self.update()

    def leaveEvent(self, event) -> None:
        self.hovered = None
        self.unsetCursor()
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        target = self._pos_at(event.position())
        if event.button() == Qt.MouseButton.LeftButton and target is not None:
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            self.attempted.emit(target)
            event.accept()
        else:
            super().mousePressEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        keys = {
            Qt.Key.Key_Up: (0, -1), Qt.Key.Key_W: (0, -1),
            Qt.Key.Key_Right: (1, 0), Qt.Key.Key_D: (1, 0),
            Qt.Key.Key_Down: (0, 1), Qt.Key.Key_S: (0, 1),
            Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_A: (-1, 0),
        }
        if self.run and event.key() in keys and event.modifiers() == Qt.KeyboardModifier.NoModifier:
            if not event.isAutoRepeat():
                x, y = self.run.position
                dx, dy = keys[event.key()]
                self.attempted.emit((x + dx, y + dy))
            event.accept()
        elif event.key() == Qt.Key.Key_Backspace or event.matches(QKeySequence.StandardKey.Undo):
            self.requested_undo.emit()
            event.accept()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event) -> None:
        if self.run is None:
            return
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        run, board = self.run, self.run.board
        ox, oy, unit, gap = self._metrics()
        side = unit * board.side + gap * (board.side - 1)
        frame = QRectF(ox - 8, oy - 8, side + 16, side + 16)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_color("#b4a17b", 48))
        p.drawRoundedRect(frame.translated(0, 2), 16, 16)
        lawn = QLinearGradient(frame.topLeft(), frame.bottomRight())
        lawn.setColorAt(0, QColor("#b5bd90"))
        lawn.setColorAt(.52, QColor("#d3d9b1"))
        lawn.setColorAt(1, QColor("#aab783"))
        p.setBrush(lawn)
        p.setPen(_pen("#9da67e", 1.15))
        p.drawRoundedRect(frame, 15, 15)
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(34):
            offset = (i * 37 % 347) / 347 * (side - 4)
            color = "#e6e7c6" if i % 3 else "#82996c"
            p.setBrush(_color(color, 140))
            p.drawEllipse(QPointF(ox + offset, oy - 4 - i % 2), 1.0, 1.0)
            p.drawEllipse(QPointF(ox + offset, oy + side + 4 + i % 2), 1.0, 1.0)
            p.drawEllipse(QPointF(ox - 4 - i % 2, oy + offset), 1.0, 1.0)
            p.drawEllipse(QPointF(ox + side + 4 + i % 2, oy + offset), 1.0, 1.0)
        trail = set(run.trace[:-1])
        picked = run.picked
        for row in range(board.side):
            for col in range(board.side):
                pos = col, row
                rect = self._cell(pos)
                is_move = run.can_step(pos)
                soil = ("#f9f1d7", "#f7ebcc", "#f6eed5", "#f5e9ce")[(row * 7 + col * 11) % 4]
                border = "#d9cea9"
                if pos in board.rocks:
                    soil, border = "#dfdfc8", "#d1d3b7"
                elif pos == board.goal:
                    soil, border = ("#f9e4a7", "#cd994b") if run.collected >= board.required_seeds else ("#f4e6c4", "#d7c28c")
                elif pos == run.position:
                    soil, border = "#e4eacd", "#879b66"
                elif is_move:
                    soil, border = ("#e9e9bd", "#ad9d58") if pos == self.hovered else ("#f5e9bf", "#c2b06c")
                elif pos in trail:
                    soil, border = "#ece8cc", "#dad3aa"
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(_color("#6d7950", 90))
                p.drawRoundedRect(rect.translated(0, 2.2), 9, 9)
                stone = QLinearGradient(rect.topLeft(), rect.bottomRight())
                stone.setColorAt(0., QColor(soil).lighter(104))
                stone.setColorAt(.72, QColor(soil))
                stone.setColorAt(1., QColor(soil).darker(104))
                p.setBrush(stone)
                p.setPen(_pen(border, 1.35 if is_move or pos == run.position else .85))
                p.drawRoundedRect(rect, 9, 9)
                p.setPen(_pen("#fffbee", .8, 145))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(rect.adjusted(2, 2, -2, -2), 7, 7)
                if pos not in board.rocks and pos != board.goal:
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(_color("#baa775", 55))
                    for k in range(7):
                        nx = ((col*23 + row*13 + k*37) % 75 + 12) / 100
                        ny = ((row*31 + col*17 + k*23) % 72 + 14) / 100
                        p.drawEllipse(QPointF(rect.x()+unit*nx, rect.y()+unit*ny), .7, .6)

        if len(self.ghost) > 1:
            ghost_path = QPainterPath(self._cell(self.ghost[0]).center())
            for pos in self.ghost[1:]:
                ghost_path.lineTo(self._cell(pos).center())
            line = _pen("#7c825e", 2.8, 140)
            line.setDashPattern([1.0, 2.1])
            p.setPen(line)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(ghost_path)

        for row in range(board.side):
            for col in range(board.side):
                pos = col, row
                rect = self._cell(pos)
                p.save()
                p.translate(rect.topLeft())
                p.scale(unit / 100, unit / 100)
                if pos == run.position:
                    if pos == board.goal:
                        _pot_icon(p, True)
                    else:
                        _paw(p, "#7c955e", 92)
                elif pos == board.goal:
                    _pot_icon(p, run.collected >= board.required_seeds)
                elif pos in board.rocks:
                    _rock_icon(p)
                elif pos in board.seeds:
                    _seed_icon(p, taken=pos in picked)
                elif pos in trail or pos == board.start:
                    _paw(p, "#9c9869", 138 if pos in trail else 102)
                else:
                    _oval(p, 16 + (3 * col % 8), 17 + (5 * row % 6), 3, 3, "#e9ddbc")
                    _oval(p, 78, 75 - (2 * row % 9), 3, 3, "#eddfb8")
                    if (row * 3 + col) % 5 == 2:
                        p.setPen(_pen("#aab287", 2.7, 160))
                        p.drawLine(QPointF(25, 76), QPointF(20, 68))
                        p.drawLine(QPointF(25, 76), QPointF(30, 67))
                if run.can_step(pos) and pos not in board.seeds and pos != board.goal:
                    _oval(p, 46, 85, 8, 6, "#c3a553")
                p.restore()

        # Mascot glides above the moss gaps; gameplay state is immediate.
        pos = self._shown
        p.save()
        p.translate(ox + pos.x() * (unit + gap), oy + pos.y() * (unit + gap))
        p.scale(unit / 100, unit / 100)
        _oval(p, 21, 83, 58, 11, "#9cac82")
        hop = 3.5 * (1 - abs(2 * self._move_phase - 1))
        if self._sprite.isNull():
            _cat_emblem(p)
        else:
            p.drawImage(QRectF(21, -5 - hop, 58, 100), self._sprite)
        if run.won:
            p.setPen(_pen("#dca748", 2.5))
            for dx, dy in ((11, 16), (86, 12), (91, 45)):
                p.drawLine(QPointF(dx-5, dy), QPointF(dx+5, dy))
                p.drawLine(QPointF(dx, dy-5), QPointF(dx, dy+5))
        p.restore()

        if self._burst_pos is not None:
            rect = self._cell(self._burst_pos)
            center = rect.center()
            t = self._burst_phase
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_color("#d9a343", int(235 * (1 - t))))
            for dx, dy in ((-.20, -.33), (.14, -.37), (.35, -.09), (-.39, .04), (.30, .29)):
                radius = 2.1 + (1 - t) * 2.4
                p.drawEllipse(center + QPointF(dx * unit * (1 + t), dy * unit * (1 + t)), radius, radius)
        p.end()


class _TownSeal(QWidget):
    """A small paper-and-gold stamp in the heading."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(65, 52)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(8, 3)
        p.rotate(-9)
        p.setPen(_pen("#d9bb76", 1.0, 220))
        p.setBrush(_color("#f3e4b9", 110))
        p.drawRoundedRect(QRectF(0, 5, 47, 39), 8, 8)
        p.save()
        p.translate(-3, -4)
        p.scale(.53, .54)
        _pot_icon(p, True)
        p.restore()
        p.end()


class PathGameWindow(QDialog):
    """Optional, closeable mini-game window; no timer or network activity while idle."""

    def __init__(
        self,
        on_result: Callable[[dict], None],
        parent: QWidget | None = None,
        *,
        history_path: Path | None = None,
    ) -> None:
        super().__init__(parent)
        self._on_result = on_result
        self._best: dict[str, tuple[int, tuple[Pos, ...]]] = {}
        self._boards: dict[str, Board] = {}
        self._rng = SystemRandom()
        self._reported = False
        self._history_path = Path(history_path) if history_path is not None else None
        self._last_level = "tutorial"
        self._last_curated = ""
        self._read_history()
        self.setObjectName("pathGame")
        self.setWindowTitle("逐光小径 · Sundot 的小小庭院")
        self.setModal(False)
        self.setMinimumSize(335, 467)
        self.resize(418, 574)
        self.setStyleSheet(_STYLE)

        root = QVBoxLayout(self)
        root.setSpacing(8)
        root.setContentsMargins(14, 12, 14, 12)

        top = QHBoxLayout()
        top.setContentsMargins(4, 0, 2, 0)
        titles = QVBoxLayout()
        titles.setSpacing(0)
        eyebrow = QLabel("SUNDOT 花园手帖  /  小径")
        eyebrow.setObjectName("eyebrow")
        heading = QLabel("逐光小径")
        heading.setObjectName("headline")
        titles.addWidget(eyebrow)
        titles.addWidget(heading)
        top.addLayout(titles, 1)
        top.addWidget(_TownSeal(self))
        root.addLayout(top)

        tabs = QHBoxLayout()
        tabs.setSpacing(5)
        self._buttons = QButtonGroup(self)
        self._level_buttons: dict[str, QPushButton] = {}
        for level, spec in LEVELS.items():
            button = QPushButton(spec.label)
            button.setProperty("role", "tab")
            button.setCheckable(True)
            button.setAutoDefault(False)
            button.setToolTip(spec.subtitle)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            button.clicked.connect(lambda _checked=False, level=level: self._pick_level(level))
            self._level_buttons[level] = button
            self._buttons.addButton(button)
            tabs.addWidget(button)
        self._curated_button = QPushButton("精选小册")
        self._curated_button.setProperty("role", "tab")
        self._curated_button.setAutoDefault(False)
        self._curated_button.setToolTip("六张手作挑战地图 · 不需要签到")
        self._curated_button.clicked.connect(self._curated_menu)
        tabs.addWidget(self._curated_button)
        root.addLayout(tabs)

        self._caption = QLabel()
        self._caption.setObjectName("subtitle")
        self._caption.setWordWrap(True)
        self._caption.setContentsMargins(3, 0, 3, 0)
        root.addWidget(self._caption)

        stats = QHBoxLayout()
        stats.setSpacing(6)
        self._steps = QLabel()
        self._seeds = QLabel()
        self._best_label = QLabel()
        for label in (self._steps, self._seeds, self._best_label):
            label.setObjectName("stat")
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            stats.addWidget(label)
        root.addLayout(stats)

        self.board_view = _BoardView(self)
        self.board_view.attempted.connect(self._step)
        self.board_view.requested_undo.connect(self._undo)
        root.addWidget(self.board_view, stretch=1)

        self._notice = QLabel()
        self._notice.setWordWrap(True)
        self._notice.setMinimumHeight(40)
        self._notice.setObjectName("notice")
        self._notice.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        root.addWidget(self._notice)

        commands = QHBoxLayout()
        commands.setSpacing(5)
        self._undo_button = QPushButton("撤回一步")
        self._retry = QPushButton("重走此图")
        self._ghost_button = QPushButton("最佳脚印")
        self._ghost_button.setObjectName("ghost")
        self._ghost_button.setCheckable(True)
        self._new = QPushButton("换一张图")
        self._new.setProperty("role", "main")
        for button in (self._undo_button, self._retry, self._ghost_button, self._new):
            button.setAutoDefault(False)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            commands.addWidget(button)
        self._undo_button.clicked.connect(self._undo)
        self._retry.clicked.connect(self._replay)
        self._ghost_button.toggled.connect(self._show_ghost)
        self._new.clicked.connect(self._new_board)
        root.addLayout(commands)

        self._help = QLabel()
        self._help.setObjectName("legend")
        self._help.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._help.setWordWrap(True)
        footer = QHBoxLayout()
        footer.setSpacing(5)
        footer.addWidget(self._help, stretch=1)
        self._code = QPushButton()
        self._code.setAutoDefault(False)
        self._code.setToolTip("输入图号回访・选中文字即可复制")
        self._code.clicked.connect(self._enter_code)
        footer.addWidget(self._code)
        root.addLayout(footer)

        if self._last_curated in CURATED:
            self._pick_curated(self._last_curated)
        else:
            self._pick_level(self._last_level)

    def _curated_menu(self) -> None:
        options = []
        for i, (cid, spec) in enumerate(CURATED.items(), 1):
            record = self._best.get(f"path:v2:curated:{cid}")
            stamp = ("金印 ✓" if record[0] == 3 else "已完成 ✓") if record else "待探索"
            options.append(f"{i:02d} · {spec.title}　{stamp}")
        current = list(CURATED).index(self._last_curated) if self._last_curated in CURATED else 0
        chosen, ok = QInputDialog.getItem(self, "精选小册", "六张亲手设计的小径，每张目标不同：",
                                          options, current, False)
        if ok and chosen in options:
            self._pick_curated(list(CURATED)[options.index(chosen)])
        self.board_view.setFocus(Qt.FocusReason.OtherFocusReason)

    def _pick_curated(self, cid: str) -> None:
        self._last_curated = cid
        self._buttons.setExclusive(False)
        for button in self._level_buttons.values():
            button.setChecked(False)
        self._buttons.setExclusive(True)
        self._load_board(make_curated(cid))
        self._write_history()

    @staticmethod
    def _format_code(board: Board) -> str:
        if board.curated_id:
            return "C-" + board.curated_id[-2:]
        prefix = {"easy": "E", "normal": "N", "hard": "H"}[board.level]
        return f"{prefix}-{board.seed:08X}"

    def _enter_code(self) -> None:
        current = self.run.board
        example = self._format_code(current) if current.level != "tutorial" else ""
        code, ok = QInputDialog.getText(
            self, "回访小径", "输入图号，或复制当前图号。\nE = 晨芽 / N = 晴径 / H = 暮影 / C-01…06 = 精选",
            text=example,
        )
        if ok and not self._activate_code(code):
            self._say("图号格式不对喵。例：N-12345678（八位以内十六进制）。", "rose")
        self.board_view.setFocus(Qt.FocusReason.OtherFocusReason)

    def _activate_code(self, code: str) -> bool:
        curated = re.fullmatch(r"C[-:\s]*0?([1-6])", code.strip().upper())
        if curated:
            self._pick_curated(f"trail-{int(curated.group(1)):02d}")
            return True
        match = re.fullmatch(r"(?:(E|N|H)[-:\s]+)?(?:0X)?([0-9A-F]{1,8})", code.strip().upper())
        if not match:
            return False
        prefix, hex_seed = match.groups()
        level = {"E": "easy", "N": "normal", "H": "hard"}.get(prefix, self.run.board.level)
        if level == "tutorial":
            level = "easy"
        board = make_board(level, int(hex_seed, 16))
        self._boards[level] = board
        self._last_level = level
        self._last_curated = ""
        self._level_buttons[level].setChecked(True)
        self._load_board(board)
        self._write_history()
        return True

    def _read_history(self) -> None:
        if self._history_path is None:
            return
        try:
            if self._history_path.stat().st_size > 128 * 1024:
                return
            raw = json.loads(self._history_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            return
        if not isinstance(raw, dict) or raw.get("version") != 1:
            return
        boards = raw.get("boards")
        if isinstance(boards, dict):
            for level in LEVELS:
                seed = boards.get(level)
                if type(seed) is int and 0 <= seed <= 0xFFFFFFFF:
                    self._boards[level] = make_board(level, seed)
        chosen = raw.get("last_level")
        if isinstance(chosen, str) and chosen in LEVELS:
            self._last_level = chosen
        curated = raw.get("last_curated")
        if isinstance(curated, str) and curated in CURATED:
            self._last_curated = curated
        records = raw.get("best")
        if not isinstance(records, list):
            return
        for record in records[-64:]:
            if not isinstance(record, dict):
                continue
            level, seed, trace = record.get("level"), record.get("seed"), record.get("trace")
            curated_id = record.get("curated_id")
            if (
                not isinstance(level, str) or level not in LEVELS
                or type(seed) is not int or not 0 <= seed <= 0xFFFFFFFF
                or not isinstance(trace, list) or not 2 <= len(trace) <= 64
                or (level == "tutorial" and seed != 0)
            ):
                continue
            if any(
                not isinstance(p, list) or len(p) != 2 or any(type(v) is not int for v in p)
                for p in trace
            ):
                continue
            if isinstance(curated_id, str) and curated_id in CURATED:
                board = make_curated(curated_id)
                if board.level != level or board.seed != seed:
                    continue
            else:
                board = make_board(level, seed)
            positions = tuple(map(tuple, trace))
            if positions[0] != board.start or len(positions) > board.budget + 1:
                continue
            attempt = Run(board)
            # Validate against actual movement rules, not the user's claimed rank.
            for tile in positions[1:]:
                if not attempt.can_step(tile):
                    break
                attempt.step(tile)
            else:
                if attempt.won:
                    key = board.challenge_id
                    rank = attempt.result()["tier"]
                    old = self._best.get(key)
                    if old is None or (rank, -attempt.steps) > (old[0], -(len(old[1]) - 1)):
                        self._best[key] = rank, positions

    def _write_history(self) -> None:
        if self._history_path is None:
            return
        temp_name = None
        try:
            self._history_path.parent.mkdir(parents=True, exist_ok=True)
            records = []
            for key, (_, trace) in list(self._best.items())[-64:]:
                _, version, level, seed_hex = key.split(":")
                if version == "v2" and level == "curated":
                    board = make_curated(seed_hex)
                    records.append({"level": board.level, "seed": board.seed, "trace": trace,
                                    "curated_id": board.curated_id})
                else:
                    records.append({"level": level, "seed": int(seed_hex, 16), "trace": trace})
            data = {
                "version": 1,
                "last_level": self._last_level,
                "last_curated": self._last_curated,
                "boards": {level: board.seed for level, board in self._boards.items()},
                "best": records,
            }
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self._history_path.parent,
                prefix=self._history_path.name + ".", suffix=".tmp", delete=False,
            ) as out:
                temp_name = out.name
                json.dump(data, out, ensure_ascii=False, separators=(",", ":"))
                out.flush()
                os.fsync(out.fileno())
            os.replace(temp_name, self._history_path)
        except OSError:
            # An unavailable optional history file never blocks the game.
            pass
        finally:
            if temp_name is not None:
                try:
                    os.unlink(temp_name)
                except OSError:
                    pass

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.board_view.setFocus(Qt.FocusReason.OtherFocusReason)

    def _pick_level(self, level: str) -> None:
        self._level_buttons[level].setChecked(True)
        previous = getattr(self, "run", None)
        if previous is not None and previous.board.level == level and not previous.board.curated_id:
            self.board_view.setFocus(Qt.FocusReason.OtherFocusReason)
            return
        if level not in self._boards:
            self._boards[level] = make_board(level, self._rng.getrandbits(32))
        self._last_level = level
        self._last_curated = ""
        self._load_board(self._boards[level])
        self._write_history()

    def _load_board(self, board: Board) -> None:
        self.run = Run(board)
        self._reported = False
        self.board_view.set_run(self.run)
        self._ghost_button.setChecked(False)
        if board.curated_id:
            spec = CURATED[board.curated_id]
            self._caption.setText(f"精选 {board.curated_id[-2:]} · {spec.title} · {spec.hint}")
        else:
            self._caption.setText(LEVELS[board.level].subtitle)
        self._help.setText("方向键 / WASD · 点击相邻格 · Backspace 撤回")
        self._code.setText(self._format_code(board) if board.level != "tutorial" else "输入图号")
        self._say(
            f"目标：至少 {board.required_seeds} 颗种子，{board.budget} 步内到花盆。"
            if board.curated_id else
            "金色小点提示可以走的格子。拿起种子后，右上角的花盆就亮了。"
            if board.level == "tutorial"
            else "至少带一颗种子到花盆。想拿满篮徽记，就试试一颗也不落下。"
        )
        self._refresh()
        self.board_view.setFocus(Qt.FocusReason.OtherFocusReason)

    def _say(self, text: str, tone: str = "plain") -> None:
        self._notice.setText(text)
        if self._notice.property("tone") != tone:
            self._notice.setProperty("tone", tone)
            self._notice.style().unpolish(self._notice)
            self._notice.style().polish(self._notice)
        self._notice.update()

    def _replay(self) -> None:
        previous_ghost = self._ghost_button.isChecked()
        self._load_board(self.run.board)
        if previous_ghost and self._ghost_button.isEnabled():
            self._ghost_button.setChecked(True)
        self._say("还是同一张图。上次走过的路，可以点「最佳脚印」回看。"
                  if self._ghost_button.isEnabled() else "回到起点，换个走法试试。")

    def _new_board(self) -> None:
        level = self.run.board.level
        if self.run.board.curated_id:
            sequence = list(CURATED)
            self._pick_curated(sequence[(sequence.index(self.run.board.curated_id) + 1) % len(sequence)])
            return
        if level == "tutorial":
            if self.run.won:
                self._pick_level("easy")
            return
        seed = self._rng.getrandbits(32)
        if seed == self.run.board.seed:
            seed = (seed + 1) & 0xFFFFFFFF
        self._boards[level] = make_board(level, seed)
        self._load_board(self._boards[level])
        self._write_history()

    def _undo(self) -> None:
        if self.run.undo():
            self._say("收回一枚脚印。用掉的步数和拾走的种子也都退回了。")
            self._refresh()
        self.board_view.setFocus(Qt.FocusReason.OtherFocusReason)

    def _show_ghost(self, checked: bool) -> None:
        data = self._best.get(self.run.board.challenge_id)
        self.board_view.ghost = data[1] if checked and data else ()
        self.board_view.update()
        self.board_view.setFocus(Qt.FocusReason.OtherFocusReason)

    def _step(self, dest: Pos) -> None:
        run = self.run
        if run.won or run.exhausted or dest == run.position:
            return
        old_count = run.collected
        action = run.step(dest)
        if action == "empty_goal":
            self._say(f"还差 {run.board.required_seeds - run.collected} 颗。凑齐目标再来，花盆会亮起来。")
        elif action == "blocked":
            x, y = dest
            if not 0 <= x < run.board.side or not 0 <= y < run.board.side:
                return
            if dest in run.board.rocks:
                self._say("石头又不是猫抓板。绕过去吧。")
            else:
                self._say("小猫步只走相邻一格，不斜跳。")
        elif action == "win":
            self._complete()
        elif action == "exhausted":
            self._say("今天的光走完了。撤回几步或重走，不会丢掉任何庭院进度。", "rose")
        elif action == "seed":
            if run.collected == len(run.board.seeds):
                self._say("一颗不少！现在稳稳走到花盆。", "gold")
            elif run.collected >= run.board.required_seeds:
                self._say("目标已凑齐。去花盆，或者继续装满口袋。", "gold")
            elif run.collected == 1:
                self._say("第一颗收到。再找找吧。", "gold")
            else:
                self._say("又一颗，裤袋有点鼓起来啦。", "gold")
        elif run.left <= 2:
            self._say(f"只剩 {run.left} 步。到不了也没关系，可以撤回。", "rose")
        elif self._notice.property("tone") in ("gold", "rose") or run.steps <= 2:
            self._say(
                "花盆在等你。继续收集也可以。"
                if run.collected >= run.board.required_seeds
                else f"还需 {run.board.required_seeds - run.collected} 颗种子，再去花盆。"
            )
        if run.collected > old_count or action == "win":
            self.board_view.flash_at(dest)
        self._refresh()

    def _complete(self) -> None:
        run = self.run
        result = run.result()
        tier = result["tier"]
        title = {1: "带回了春天", 2: "一个满满的小口袋", 3: "最短逐光"}[tier]
        if run.board.curated_id:
            title = "精选金印" if tier == 3 else "精选小路印"
        self._say(f"{title}！{run.collected}/{len(run.board.seeds)} 颗种子 · {run.steps} 步。", "gold")
        key = run.board.challenge_id
        best = self._best.get(key)
        if best is None or (tier, -run.steps) > (best[0], -(len(best[1]) - 1)):
            # Recently improved maps are retained in a small bounded history.
            self._best.pop(key, None)
            if len(self._best) >= 64:
                victim = next((k for k in self._best if ":v2:curated:" not in k), next(iter(self._best)))
                self._best.pop(victim)
            self._best[key] = tier, tuple(run.trace)
            self._write_history()
            if self._ghost_button.isChecked():
                self.board_view.ghost = tuple(run.trace)
        if not self._reported:
            self._reported = True
            self._on_result(result)

    def _refresh(self) -> None:
        run = self.run
        best = self._best.get(run.board.challenge_id)
        self._steps.setText(f"余 {run.left} / {run.board.budget} 步")
        self._seeds.setText(f"种子 {run.collected} / {run.board.required_seeds}" if run.board.curated_id
                            else f"种子 {run.collected} / {len(run.board.seeds)}")
        self._seeds.setToolTip(f"地图共有 {len(run.board.seeds)} 颗种子")
        self._best_label.setText(f"最佳 {len(best[1]) - 1} 步" if best else "最佳 · 暂无")
        self._best_label.setToolTip(
            ("精选路线优先达成指定目标并比较步数。" if run.board.curated_id
             else "最佳路线优先完整收齐种子，再比较步数。")
            + (f" 本图目标最短 {run.board.optimal_steps} 步。" if run.won else "")
        )
        self._undo_button.setEnabled(run.steps > 0 and not run.won)
        self._retry.setEnabled(run.steps > 0)
        self._ghost_button.setEnabled(best is not None)
        self._new.setEnabled(run.board.level != "tutorial" or run.won)
        self._new.setText("下一篇精选" if run.board.curated_id else
                          ("下一关：晨芽" if run.board.level == "tutorial" else "换一张图"))
        completed = sum(f"path:v2:curated:{cid}" in self._best for cid in CURATED)
        self._curated_button.setText(f"精选 {completed}/{len(CURATED)}")
        self.board_view.sync_position()
        self.board_view.update()


if __name__ == "__main__":
    app = QApplication([])
    game = PathGameWindow(print)
    game.show()
    raise SystemExit(app.exec())
