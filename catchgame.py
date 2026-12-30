"""Windblown Sunflower Seeds: an offline, optional Sundot mini-game."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import random
import time
from uuid import uuid4

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import (
    QColor, QFont, QKeyEvent, QLinearGradient, QMouseEvent, QPainter,
    QPainterPath, QPen, QPixmap, QPolygonF, QRadialGradient,
)
from PySide6.QtWidgets import (
    QButtonGroup, QDialog, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
    QVBoxLayout, QWidget,
)


W, H = 560.0, 320.0
CATCH_Y = 268.0
BASKET_HALF = 29.0
INK, MUTED, OLIVE = "#57442f", "#786b52", "#607450"
GOLD, CREAM = "#e6ac46", "#fff9e8"


@dataclass(frozen=True)
class Difficulty:
    label: str
    seconds: float
    goal: int
    interval: float
    speed: float
    wind: float
    hazards: float


LEVELS = {
    "breeze": Difficulty("微风", 38.0, 24, .91, 101, 35, .15),
    "gust": Difficulty("阵风", 42.0, 43, .72, 123, 76, .22),
    "whirl": Difficulty("旋风", 46.0, 67, .56, 147, 112, .28),
}
CHALLENGES = {
    "breeze": ("combo", "风中旋律", "获胜并达成八连击", 8),
    "gust": ("gold", "一篮金光", "获胜且接住五颗金籽", 5),
    "whirl": ("clean", "风的默契", "获胜且不接到石子或落叶", 0),
}
KIND_COLORS = {"seed": "#ad762b", "gold": "#c28b1d", "leaf": "#668550", "stone": "#746d6c"}


@dataclass
class Falling:
    kind: str
    x: float
    y: float
    vy: float
    phase: float
    spin: float
    size: float


@dataclass
class Burst:
    x: float
    y: float
    age: float
    text: str
    color: str
    phase: float


class CatchRound:
    """Deterministic physics for a seeded round; no persistence or UI side effects."""

    def __init__(self, difficulty: str, seed: int | None = None):
        self.difficulty = difficulty
        self.level = LEVELS[difficulty]
        self.challenge_id = "catch-" + uuid4().hex
        self.rng = random.Random(seed)
        self.elapsed = 0.0
        self.score = 0
        self.combo = 0
        self.best_combo = 0
        self.x = W / 2
        self.seed_count = 0
        self.gold_count = 0
        self.hazard_count = 0
        self.items: list[Falling] = []
        self.bursts: list[Burst] = []
        self.shake = 0.0
        self.next_spawn = .34
        self.last_hazard = -10.0
        self.spawn_no = 0
        self.wind_sign = self.rng.choice((-1, 1))

    @property
    def done(self) -> bool:
        return self.elapsed >= self.level.seconds

    @property
    def left(self) -> float:
        return max(0., self.level.seconds - self.elapsed)

    @property
    def won(self) -> bool:
        return self.score >= self.level.goal

    def challenge_progress(self) -> tuple[int, int]:
        metric = {"breeze": self.best_combo, "gust": self.gold_count,
                  "whirl": self.hazard_count}[self.difficulty]
        return metric, CHALLENGES[self.difficulty][3]

    @property
    def challenge_achieved(self) -> bool:
        value, target = self.challenge_progress()
        return self.done and self.won and (value == target if self.difficulty == "whirl" else value >= target)

    def wind_at(self, elapsed: float) -> float:
        # Gusts ramp in and fade out. A readable sign precedes their arrival.
        t = elapsed - 5.0
        if t < 0:
            return 0.0
        period = 8.0
        index, age = divmod(t, period)
        if age >= 3.5:
            return 0.
        direction = self.wind_sign * (-1 if int(index) % 2 else 1)
        return self.level.wind * direction * math.sin(math.pi * age / 3.5)

    def gust_warning(self) -> int:
        if 4.0 <= self.elapsed < 5.0:
            return self.wind_sign
        if self.elapsed < 5:
            return 0
        index, age = divmod(self.elapsed - 5.0, 8.0)
        if age >= 7.0:
            return self.wind_sign * (1 if int(index) % 2 else -1)
        return 0

    def _spawn(self) -> None:
        self.spawn_no += 1
        rng, level = self.rng, self.level
        # The opening seeds are close enough to learn the controls without surprise.
        if self.spawn_no <= 3:
            x = W / 2 + (0, -90, 108)[self.spawn_no - 1]
            kind = "gold" if self.spawn_no == 3 else "seed"
        else:
            x = rng.uniform(55, W - 55)
            if (self.spawn_no % 6 == 0 or rng.random() < .11):
                kind = "gold"
            elif self.elapsed - self.last_hazard >= 1.40 and rng.random() < level.hazards:
                kind = rng.choice(("leaf", "stone"))
                self.last_hazard = self.elapsed
            else:
                kind = "seed"

        size = {"seed": 10., "gold": 12., "leaf": 13., "stone": 12.}[kind]
        weight = {"seed": 1., "gold": .86, "leaf": .77, "stone": 1.24}[kind]
        progress = self.elapsed / level.seconds
        speed = level.speed * weight * (1 + .21 * progress) * rng.uniform(.91, 1.10)
        self.items.append(Falling(kind, x, -14., speed, rng.uniform(0, 6.283),
                                  rng.choice((-1, 1)) * rng.uniform(.9, 2.2), size))
        # A final, visible item has time to fall before the buzzer.
        self.next_spawn += level.interval * (1.04 - .22 * progress) * rng.uniform(.86, 1.18)

    def _catch(self, item: Falling) -> None:
        kind = item.kind
        if kind in ("stone", "leaf"):
            self.hazard_count += 1
        if kind == "stone":
            loss = min(3, self.score)
            self.score -= loss
            self.combo = 0
            self.shake = .32
            msg = f"石子！−{loss}" if loss else "当啷！"
        elif kind == "leaf":
            self.combo = 0
            self.shake = .15
            msg = "落叶打断连击"
        else:
            self.combo += 1
            self.best_combo = max(self.best_combo, self.combo)
            self.seed_count += 1
            self.gold_count += int(kind == "gold")
            base = 4 if kind == "gold" else 1
            bonus = min(2, self.combo // 4)
            self.score += base + bonus
            msg = f"+{base + bonus}" + (" 金籽" if kind == "gold" else "")
            if bonus:
                msg += f"  ×{self.combo}"
        self.bursts.append(Burst(item.x, CATCH_Y - 6, 0, msg, KIND_COLORS[kind], item.phase))

    def advance(self, dt: float, axis: int = 0, target_x: float | None = None) -> None:
        if self.done:
            return
        dt = max(0., min(.07, dt, self.left))
        self.elapsed = min(self.level.seconds, self.elapsed + dt)
        # Small epsilon guarantees that reaching the buzzer terminates the round.
        if self.level.seconds - self.elapsed < 1.e-7:
            self.elapsed = self.level.seconds
        self.shake = max(0., self.shake - dt)
        old_x = self.x
        if axis:
            self.x += axis * dt * 360.
        elif target_x is not None:
            gap = target_x - self.x
            self.x += math.copysign(min(abs(gap), 560. * dt), gap)
        self.x = max(BASKET_HALF + 8, min(W - BASKET_HALF - 8, self.x))
        if self.elapsed >= self.next_spawn and self.left > 2.9:
            self._spawn()

        survivors = []
        gust = self.wind_at(self.elapsed)
        for item in self.items:
            old_y = item.y
            old_item_x = item.x
            coupling = {"seed": .65, "gold": .43, "leaf": 1.15, "stone": .21}[item.kind]
            drift = math.sin(self.elapsed * 2.4 + item.phase) * (22. if item.kind == "leaf" else 11.)
            item.x = max(14., min(W - 14., item.x + (gust * coupling + drift) * dt))
            item.y += item.vy * dt
            if old_y < CATCH_Y <= item.y:
                impact = (CATCH_Y - old_y) / (item.y - old_y)
                hit_x = old_item_x + (item.x - old_item_x) * impact
                basket_x = old_x + (self.x - old_x) * impact
                if abs(hit_x - basket_x) <= BASKET_HALF + item.size * .40:
                    self._catch(item)
                    continue
                if item.kind in ("seed", "gold") and self.combo > 0:
                    self.combo -= 1
            if item.y < H + 17:
                survivors.append(item)
        self.items = survivors
        for burst in self.bursts:
            burst.age += dt
        self.bursts = [b for b in self.bursts if b.age < .94]

    def result(self) -> dict:
        return {
            "won": self.won,
            "score": self.score,
            "best_combo": self.best_combo,
            "gold_count": self.gold_count,
            "hazard_count": self.hazard_count,
            "challenge_achieved": self.challenge_achieved,
            "challenge_id": self.challenge_id,
            "difficulty": self.difficulty,
        }


def font(size: int, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    f = QFont("Microsoft YaHei UI")
    f.setPixelSize(size)
    f.setWeight(weight)
    return f


def pen(color: str, width: float = 1.) -> QPen:
    p = QPen(QColor(color), width)
    p.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return p


def ellipse(p: QPainter, x: float, y: float, rx: float, ry: float, color: str) -> None:
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    p.drawEllipse(QRectF(x - rx, y - ry, rx * 2, ry * 2))


class CatchField(QWidget):
    """One scalable scene; controls stay in Qt widgets outside the field."""

    def __init__(self, game: CatchGameWindow):
        super().__init__(game)
        self.game = game
        self.setMinimumSize(452, 258)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setAccessibleName("葵花籽接取区，左右方向键或移动鼠标")
        atlas = QPixmap(str(Path(__file__).resolve().parent / "assets" / "spritesheet-extended.png"))
        self.mascot = atlas.copy(6 * 192, 0, 192, 208) if atlas.width() >= 7 * 192 else QPixmap()
        self.backdrop = QPixmap(str(Path(__file__).resolve().parent / "assets" / "catch_scene.png"))
        self.walkers = {}
        self.idles = []
        self.cheers = []
        self.sulks = []
        if atlas.width() >= 8*192 and atlas.height() >= 6*208:
            self.idles = [atlas.copy(c*192, 0, 192, 208) for c in range(6)]
            self.cheers = [atlas.copy(c*192, 3*208, 192, 208) for c in range(4)]
            self.sulks = [atlas.copy(c*192, 5*208, 192, 208) for c in range(8)]
        if atlas.width() >= 8 * 192 and atlas.height() >= 3 * 208:
            for facing, row in ((1, 1), (-1, 2)):
                self.walkers[facing] = [atlas.copy(c * 192, row * 208, 192, 208) for c in range(8)]

    def sizeHint(self) -> QSize:
        return QSize(548, 313)

    def transform_scene(self) -> tuple[float, float, float]:
        scale = min(self.width() / W, self.height() / H)
        return scale, (self.width() - W * scale) / 2, (self.height() - H * scale) / 2

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        scale, x, y = self.transform_scene()
        pos = event.position()
        if self.game.phase == "running" and x <= pos.x() <= x + W * scale and y <= pos.y() <= y + H * scale:
            self.game.aim((pos.x() - x) / scale)
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        self.mouseMoveEvent(event)

    def leaveEvent(self, event: QEvent) -> None:
        self.game.aim(None)
        super().leaveEvent(event)

    @staticmethod
    def _path(p: QPainter, path: QPainterPath, brush: str) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(brush))
        p.drawPath(path)

    def _scenery(self, p: QPainter, elapsed: float) -> None:
        if not self.backdrop.isNull():
            # Cover crop; preserve the illustration proportions and soften the
            # active flight area slightly to keep tiny items legible.
            sw, sh = float(self.backdrop.width()), float(self.backdrop.height())
            source_h = min(sh, sw * H / W)
            source_w = min(sw, sh * W / H)
            source = QRectF((sw-source_w)/2, (sh-source_h)/2, source_w, source_h)
            p.drawPixmap(QRectF(0, 0, W, H), self.backdrop, source)
            p.fillRect(QRectF(0, 0, W, H), QColor(255, 248, 215, 35))
            self._catch_line(p)
            return
        sky = QLinearGradient(0, 0, 0, H)
        sky.setColorAt(0., QColor("#fff5d7"))
        sky.setColorAt(.54, QColor("#f6efd2"))
        sky.setColorAt(1., QColor("#e2e4b7"))
        p.fillRect(QRectF(0, 0, W, H), sky)
        glow = QRadialGradient(458, 70, 106)
        glow.setColorAt(0., QColor(252, 202, 104, 100))
        glow.setColorAt(1., QColor(250, 208, 119, 0))
        p.fillRect(QRectF(345, 0, 210, 175), glow)
        ellipse(p, 458, 70, 29, 29, "#f6d48e")
        # Scalloped clouds and grassy contours are intentionally quiet behind the game.
        p.setOpacity(.55)
        for cx, cy, sz in ((101, 61, 1.), (333, 43, .58), (161, 93, .44)):
            for dx, dy, rx, ry in ((-29, 4, 20, 7), (-5, 0, 23, 11), (19, 3, 21, 7)):
                ellipse(p, cx + dx * sz, cy + dy * sz, rx * sz, ry * sz, "#fffef0")
        p.setOpacity(1.)
        for height, tone in ((202, "#dcdcb3"), (225, "#d6d8a5"), (252, "#c9d19d")):
            hill = QPainterPath(QPointF(0, height + 19))
            hill.cubicTo(93, height - 57, 191, height + 42, 287, height + 10)
            hill.cubicTo(404, height - 40, 495, height + 11, 560, height - 19)
            hill.lineTo(W, H)
            hill.lineTo(0, H)
            hill.closeSubpath()
            self._path(p, hill, tone)
        soil = QPainterPath(QPointF(0, 288))
        soil.quadTo(279, 308, W, 287)
        soil.lineTo(W, H)
        soil.lineTo(0, H)
        soil.closeSubpath()
        self._path(p, soil, "#bbc790")
        p.setPen(pen("#a4b47d", 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        for i in range(39):
            x = 17. + i * 14.9
            y = 301. + 8 * math.sin(i * 1.17)
            p.drawLine(QPointF(x, y), QPointF(x + 3.7, y - 4.3))
        for x, y, factor in ((25, 295, .57), (49, 301, .43), (518, 296, .45), (537, 292, .62)):
            self._plant(p, x, y, factor, elapsed)
        self._catch_line(p)

    @staticmethod
    def _catch_line(p: QPainter) -> None:
        # Flight lane: lightly dotted at the catch line, distinct from the ground.
        ln = pen("#778b5a", 1.2)
        ln.setStyle(Qt.PenStyle.DotLine)
        p.setPen(ln)
        p.setOpacity(.56)
        p.drawLine(QPointF(27, CATCH_Y), QPointF(W - 27, CATCH_Y))
        p.setOpacity(1.)

    def _plant(self, p: QPainter, x: float, y: float, scale: float, t: float) -> None:
        p.save()
        p.translate(x, y)
        p.scale(scale, scale)
        bend = math.sin(t * 1.4 + x) * 5
        stem = QPainterPath(QPointF(0, 0))
        stem.quadTo(-5, -31, bend, -61)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(pen("#748b57", 3.4))
        p.drawPath(stem)
        for side, level in ((-1, -28), (1, -43)):
            leaf = QPainterPath(QPointF(0, level))
            leaf.cubicTo(side * 6, level - 15, side * 20, level - 14, side * 24, level - 18)
            leaf.cubicTo(side * 25, level - 3, side * 7, level + 2, 0, level)
            self._path(p, leaf, "#88a05f")
        for n in range(10):
            a = n * math.tau / 10
            ellipse(p, bend + math.cos(a) * 13, -61 + math.sin(a) * 13, 5, 7, "#ebb94e")
        ellipse(p, bend, -61, 10, 10, "#aa7943")
        ellipse(p, bend - 2, -63, 4.2, 3.6, "#c59452")
        p.restore()

    def _winds(self, p: QPainter, round_: CatchRound) -> None:
        gust = round_.wind_at(round_.elapsed)
        warning = round_.gust_warning()
        if abs(gust) < 9 and not warning:
            return
        sign = 1 if gust > 0 or (warning == 1 and gust == 0) else -1
        phase = round_.elapsed * (53. if sign > 0 else -53.)
        p.setOpacity(.27 + min(.24, abs(gust) / 400))
        p.setPen(pen("#849773", 1.8))
        p.setBrush(Qt.BrushStyle.NoBrush)
        for i in range(5):
            x = (phase + 138 * i) % (W + 78) - 40
            y = 65 + (i * 47) % 147
            trail = QPainterPath(QPointF(x, y))
            trail.cubicTo(x + 18 * sign, y - 11, x + 29 * sign, y + 9,
                          x + 46 * sign, y + 1)
            p.drawPath(trail)
        p.setOpacity(1.)
        if warning and abs(gust) < 9:
            caption = "即将向右吹 →" if sign > 0 else "← 即将向左吹"
        else:
            caption = "风往右吹 →" if sign > 0 else "← 风往左吹"
        p.setFont(font(12, QFont.Weight.DemiBold))
        p.setPen(QColor(OLIVE))
        p.drawText(QRectF(14, 12, 148, 25), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, caption)

    @staticmethod
    def _item(p: QPainter, kind: str, x: float, y: float, s: float, rot: float = 0.) -> None:
        p.save()
        p.translate(x, y)
        p.rotate(rot)
        if kind in ("seed", "gold"):
            golden = kind == "gold"
            if golden:
                ellipse(p, 0, 0, s * 1.65, s * 1.65, "#fae5a2")
            shape = QPainterPath(QPointF(0, -s * 1.16))
            shape.cubicTo(s * .9, -s * .86, s * .86, s * .52, 0, s * 1.05)
            shape.cubicTo(-s * .88, s * .54, -s * .87, -s * .76, 0, -s * 1.16)
            p.setPen(pen("#9e6e39" if golden else "#865935", 1.25))
            p.setBrush(QColor("#f9cd61" if golden else "#bc874b"))
            p.drawPath(shape)
            p.setPen(pen("#fff0a6" if golden else "#f4cea1", 1.5))
            streak = QPainterPath(QPointF(0, -s * .80))
            streak.quadTo(s * .28, -s * .1, 0, s * .65)
            p.drawPath(streak)
            if golden:
                p.drawLine(QPointF(s * .76, -s * .88), QPointF(s * 1.13, -s * 1.22))
        elif kind == "leaf":
            shape = QPainterPath(QPointF(-s, s * .62))
            shape.cubicTo(-s * 1.16, -s * .63, s * .04, -s * .87, s * .97, -s * .85)
            shape.cubicTo(s * .96, s * .19, s * .13, s * .89, -s, s * .62)
            p.setPen(pen("#55704b", 1.45))
            p.setBrush(QColor("#91a96a"))
            p.drawPath(shape)
            p.setPen(pen("#e7eed2", 1.1))
            p.drawLine(QPointF(-s * .77, s * .44), QPointF(s * .68, -s * .65))
        else:
            poly = [(-.92, .54), (-1, -.19), (-.54, -.72), (.30, -.84),
                    (.79, -.42), (1., .28), (.56, .66), (-.39, .77)]
            p.setPen(pen("#777276", 1.55))
            p.setBrush(QColor("#a49c9e"))
            p.drawPolygon(QPolygonF([QPointF(s * a, s * b) for a, b in poly]))
            p.setPen(pen("#dad1cd", 1.4))
            p.drawLine(QPointF(-s * .57, -s * .31), QPointF(s * .23, -s * .57))
        p.restore()

    def _companion(self, p: QPainter, round_: CatchRound) -> None:
        if self.mascot.isNull():
            return
        # An actual transparent character sprite moves with the basket. It is
        # offset from the hit region and drawn behind flying items, not a collider.
        side = 1 if round_.x < 72 else -1
        x = round_.x + side * 45
        picture = self.mascot
        moving = False
        facing = side
        aim = self.game._aim
        direction = int(bool(self.game._keys & {Qt.Key.Key_Right, Qt.Key.Key_D})) - int(
            bool(self.game._keys & {Qt.Key.Key_Left, Qt.Key.Key_A}))
        if self.game.phase == "running":
            if direction:
                moving, facing = True, direction
            elif aim is not None and abs(aim - round_.x) > 4:
                moving, facing = True, 1 if aim > round_.x else -1
        recent = next((b for b in reversed(round_.bursts) if b.age < .58), None)
        if moving and facing in self.walkers:
            picture = self.walkers[facing][int(round_.elapsed * 12) % 8]
        elif recent and recent.text.startswith("+") and self.cheers:
            picture = self.cheers[min(len(self.cheers)-1, int(recent.age*9))]
        elif recent and not recent.text.startswith("+") and self.sulks:
            picture = self.sulks[min(len(self.sulks)-1, int(recent.age*14))]
        elif self.idles:
            picture = self.idles[int(round_.elapsed * 3) % len(self.idles)]
        p.setOpacity(.24)
        ellipse(p, x, 306, 17, 4, "#32472d")
        p.setOpacity(1.)
        p.drawPixmap(QRectF(x - 34, 232, 68, 74), picture, QRectF(picture.rect()))

    def _basket(self, p: QPainter, round_: CatchRound) -> None:
        x = round_.x
        if round_.shake:
            x += math.sin(120 * round_.elapsed) * round_.shake * 21
        p.save()
        p.translate(x, CATCH_Y)
        ellipse(p, 1, 28, 37, 6.5, "#a9b580")
        recent = next((b for b in reversed(round_.bursts) if b.age < .31 and b.text.startswith("+")), None)
        if recent:
            p.setOpacity(.46 * (1-recent.age/.31))
            ellipse(p, 0, -1, 39+recent.age*25, 13+recent.age*16, "#fff4b1")
            p.setOpacity(1.)
        p.setPen(pen("#99693d", 2.3))
        p.setBrush(QColor("#a87644"))
        p.drawEllipse(QRectF(-33, -5, 66, 13))
        body = QPainterPath(QPointF(-32, 1))
        body.lineTo(-24, 21)
        body.quadTo(0, 32, 24, 21)
        body.lineTo(32, 1)
        body.quadTo(0, 10, -32, 1)
        p.setBrush(QColor("#e1ad62"))
        p.drawPath(body)
        p.save()
        p.setClipPath(body)
        p.setPen(pen("#c28d50", 1.3))
        for n in range(-4, 5):
            p.drawLine(QPointF(n * 8, 1), QPointF(n * 7 - 1, 27))
        for level in (12, 18, 24):
            row = QPainterPath(QPointF(-33, level - 4))
            row.quadTo(0, level + 7, 33, level - 4)
            p.drawPath(row)
        p.restore()
        p.setPen(pen("#f1cb87", 2.5))
        rim = QPainterPath(QPointF(-31, 1))
        rim.quadTo(0, 12, 31, 1)
        p.drawPath(rim)
        # A little Sundot flower stitched on the basket.
        for i in range(8):
            angle = math.tau * i / 8
            ellipse(p, math.cos(angle) * 5, 16 + math.sin(angle) * 5, 2.3, 2.8, "#ffe09b")
        ellipse(p, 0, 16, 3.25, 3.25, "#91643b")
        p.restore()

    def _feedback(self, p: QPainter, round_: CatchRound) -> None:
        for b in round_.bursts:
            p.setOpacity(max(0., min(1., (1. - b.age) * 2.5)))
            positive = b.text.startswith("+")
            dark = "#80511b" if positive else "#634d42"
            p.setFont(font(14, QFont.Weight.Bold))
            width = min(138., 21. + p.fontMetrics().horizontalAdvance(b.text))
            tx = max(width/2+6, min(W-width/2-6, b.x))
            card = QRectF(tx-width/2, b.y-33-35*b.age, width, 23)
            p.setBrush(QColor("#fff3ce" if positive else "#f9ebdc"))
            p.setPen(pen("#c9ab67" if positive else "#b9a68d", .85))
            p.drawRoundedRect(card, 9, 9)
            p.setPen(QColor(dark))
            p.drawText(card, Qt.AlignmentFlag.AlignCenter, b.text)
            for n in range(6):
                a = n * math.tau / 6 + b.phase
                dist = 7 + b.age * 39
                ellipse(p, b.x + math.cos(a) * dist, b.y + math.sin(a) * dist - 14 * b.age,
                        2.4 - b.age, 2.4 - b.age, b.color)
        p.setOpacity(1.)
        if round_.combo >= 4 and self.game.phase == "running":
            tier = "阳光盛开" if round_.combo >= 8 else "暖阳连击"
            card = QRectF(W-132, 10, 118, 25)
            p.setBrush(QColor("#fff2c9"))
            p.setPen(pen("#d6ab54", .9))
            p.drawRoundedRect(card, 11, 11)
            p.setFont(font(12, QFont.Weight.Bold))
            p.setPen(QColor("#80511b"))
            p.drawText(card, Qt.AlignmentFlag.AlignCenter, f"{tier} ×{round_.combo}")

    def _overlay(self, p: QPainter) -> None:
        phase = self.game.phase
        round_ = self.game.round
        if phase == "running":
            return
        p.fillRect(QRectF(0, 0, W, H), QColor(253, 247, 225, 99))
        card = QRectF(73, 73, 414, 173)
        p.setBrush(QColor("#fffaeb"))
        p.setPen(pen("#d8c597", 1.55))
        p.drawRoundedRect(card, 20, 20)
        if not self.mascot.isNull():
            ellipse(p, 135, 164, 41, 45, "#f5e6ba")
            p.drawPixmap(QRectF(88, 108, 94, 102), self.mascot,
                         QRectF(0, 0, self.mascot.width(), self.mascot.height()))
        else:
            self._plant(p, 132, 198, 1.1, 0)
        if phase == "ready":
            title, line1, line2 = "来接一点阳光吧", "接住种子和金籽，躲开石子与落叶。", "鼠标或 ← → 移动花篮，空格开始。"
        elif phase == "paused":
            title, line1, line2 = "风也歇一会儿", "进度不会丢失。", "点击「继续」或按空格返回。"
        else:
            title = "满载而归！" if round_.won else "这趟也有收获"
            line1 = f"得分 {round_.score} / 目标 {round_.level.goal}　·　连击 {round_.best_combo}"
            line2 = (f"★ {CHALLENGES[round_.difficulty][1]} · 挑战达成！" if round_.challenge_achieved
                     else f"接到 {round_.seed_count} 颗种子（{round_.gold_count} 颗金籽）")
        p.setPen(QColor(INK))
        p.setFont(font(23, QFont.Weight.Bold))
        p.drawText(QRectF(192, 110, 277, 35), Qt.AlignmentFlag.AlignVCenter, title)
        p.setPen(QColor(MUTED))
        p.setFont(font(13))
        p.drawText(QRectF(193, 154, 275, 25), Qt.AlignmentFlag.AlignVCenter, line1)
        p.drawText(QRectF(193, 181, 275, 25), Qt.AlignmentFlag.AlignVCenter, line2)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        scale, x, y = self.transform_scene()
        p.translate(x, y)
        p.scale(scale, scale)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0, 0, W, H), 18, 18)
        p.setClipPath(clip)
        round_ = self.game.round
        self._scenery(p, round_.elapsed)
        self._winds(p, round_)
        if self.game.phase != "ready":
            self._companion(p, round_)
        for item in round_.items:
            # Small cream rim separates a collectible from illustrated hills.
            p.setOpacity(.34)
            ellipse(p, item.x, item.y, item.size + 2, item.size + 2, "#fff8e9")
            p.setOpacity(1.)
            rotation = math.sin(item.phase + round_.elapsed * item.spin) * (55. if item.kind == "leaf" else 23.)
            self._item(p, item.kind, item.x, item.y, item.size, rotation)
        self._basket(p, round_)
        self._feedback(p, round_)
        self._overlay(p)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(pen("#d0c298", 2.))
        p.drawRoundedRect(QRectF(1, 1, W - 2, H - 2), 17, 17)
        p.end()


def load_history(path: Path | None) -> dict[str, dict[str, int]]:
    """A broken or missing history file never prevents the game opening."""
    if path is None:
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {}
        cleaned = {}
        for key in LEVELS:
            entry = data.get(key)
            if isinstance(entry, dict):
                score, combo = entry.get("score"), entry.get("best_combo")
                if type(score) is int and 0 <= score <= 100000:
                    cleaned[key] = {"score": score, "best_combo": combo if type(combo) is int and 0 <= combo <= 100000 else 0}
        completed = data.get("_challenges")
        if isinstance(completed, list):
            known = {r[0] for r in CHALLENGES.values()}
            flags = list(dict.fromkeys(x for x in completed if isinstance(x, str) and x in known))
            if flags:
                cleaned["_challenges"] = flags
        return cleaned
    except (OSError, ValueError, UnicodeError, RecursionError):
        return {}


def save_history(path: Path | None, history: dict[str, dict[str, int]]) -> bool:
    if path is None:
        return False
    temp = path.with_name(path.name + "." + uuid4().hex + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with temp.open("w", encoding="utf-8") as f:
            json.dump(history, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, path)
        return True
    except OSError:
        return False
    finally:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass


class CatchGameWindow(QDialog):
    """Standalone nonmodal window. The host owns any rewards and save data."""

    def __init__(self, on_result: Callable[[dict], None], parent: QWidget | None = None, *, history_path: Path | None = None):
        super().__init__(parent)
        self.on_result = on_result
        self.phase = "ready"
        self.round = CatchRound("breeze")
        self.history_path = Path(history_path) if history_path is not None else None
        self.history = load_history(self.history_path)
        self._delivered = False
        self._last_tick = 0.
        self._stat_refreshed = -1.0
        self._keys: set[int] = set()
        self._aim: float | None = None

        self.setWindowTitle("风中的葵花籽 · Sundot 的小小庭院")
        self.setObjectName("SundotCatchGame")
        self.setWindowModality(Qt.WindowModality.NonModal)
        self.resize(604, 510)
        self.setMinimumSize(508, 452)
        self.setStyleSheet("""
            QDialog#SundotCatchGame { background: #fbf6e5; color: #57442f; }
            QLabel#CatchTitle { color: #57442f; font: bold 23px "Microsoft YaHei UI"; }
            QLabel#CatchSub { color: #786b52; font: 12px "Microsoft YaHei UI"; }
            QLabel#CatchStory { color: #786b52; font: 11px "Microsoft YaHei UI"; }
            QLabel#CatchPill, QLabel#CatchTime {
                color: #526249; background: #eeeed7; border-radius: 10px;
                border: 1px solid #dfdfc0; padding: 4px 9px;
                font: bold 13px "Microsoft YaHei UI";
            }
            QLabel#CatchTime { color: #835c2e; background: #f5e8c9; border-color: #e4d2a6; }
            QPushButton#CatchMode, QPushButton#CatchPlain, QPushButton#CatchPrimary {
                color: #67513a; background: #f3ecd6; border-radius: 9px;
                border: 1px solid #ddd0ad; padding: 5px 13px;
                font: 12px "Microsoft YaHei UI";
            }
            QPushButton#CatchMode:checked, QPushButton#CatchPrimary {
                color: #fcfaed; background: #657b55; border-color: #596e4b; font-weight: bold;
            }
            QPushButton#CatchMode:!checked:hover, QPushButton#CatchPlain:hover { background: #f9ecca; }
            QPushButton#CatchPrimary:hover, QPushButton#CatchMode:checked:hover { background: #70895c; }
            QPushButton#CatchPrimary:pressed, QPushButton#CatchMode:checked:pressed { background: #536a43; }
            QPushButton#CatchMode:disabled, QPushButton#CatchPlain:disabled {
                color: #978c74; background: #f1ebdc; border-color: #e5ddc8;
            }
            QPushButton#CatchMode:checked:disabled { color: #525e44; background: #e1e5ca; border-color: #cdd3b3; }
            QPushButton#CatchPrimary:focus, QPushButton#CatchPlain:focus, QPushButton#CatchMode:focus {
                border: 2px solid #b98a48; padding: 4px 12px;
            }
        """)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(19, 14, 19, 14)
        outer.setSpacing(9)

        top = QHBoxLayout()
        top.setSpacing(7)
        title = QLabel("风中的葵花籽")
        title.setObjectName("CatchTitle")
        top.addWidget(title)
        top.addStretch()
        self.level_group = QButtonGroup(self)
        self.level_group.setExclusive(True)
        self.level_buttons = {}
        for key, level in LEVELS.items():
            b = QPushButton(level.label)
            b.setObjectName("CatchMode")
            b.setCheckable(True)
            b.setChecked(key == "breeze")
            b.setToolTip(f"{int(level.seconds)} 秒 · 目标 {level.goal} 分")
            b.clicked.connect(lambda checked=False, key=key: self._choose(key))
            self.level_group.addButton(b)
            self.level_buttons[key] = b
            top.addWidget(b)
        outer.addLayout(top)

        stats = QHBoxLayout()
        stats.setSpacing(7)
        self.time_label = QLabel()
        self.time_label.setMinimumWidth(86)
        self.time_label.setObjectName("CatchTime")
        self.score_label = QLabel()
        self.score_label.setMinimumWidth(108)
        self.score_label.setObjectName("CatchPill")
        self.combo_label = QLabel()
        self.combo_label.setMinimumWidth(125)
        self.combo_label.setObjectName("CatchPill")
        for lab in (self.time_label, self.score_label, self.combo_label):
            lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lab.setMinimumHeight(27)
            stats.addWidget(lab)
        self.best_label = QLabel()
        self.best_label.setObjectName("CatchSub")
        stats.addStretch()
        stats.addWidget(self.best_label)
        outer.addLayout(stats)
        self.challenge_label = QLabel()
        self.challenge_label.setObjectName("CatchStory")
        self.challenge_label.setWordWrap(True)
        self.challenge_label.setStyleSheet("color:#667951;background:#edf0da;border-radius:8px;padding:5px 9px;")
        self.challenge_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        outer.addWidget(self.challenge_label)

        self.field = CatchField(self)
        outer.addWidget(self.field, 1)

        details = QLabel("普通籽 +1　·　金籽 +4　·　石子 −3　·　落叶断连击　·　每 4 连击加分")
        details.setObjectName("CatchStory")
        details.setWordWrap(True)
        details.setAlignment(Qt.AlignmentFlag.AlignCenter)
        outer.addWidget(details)

        bottom = QHBoxLayout()
        bottom.setSpacing(7)
        controls = QLabel("← → / A D 或鼠标移动　·　空格 暂停")
        controls.setWordWrap(True)
        controls.setObjectName("CatchSub")
        bottom.addWidget(controls, 1)
        self.reset_button = QPushButton("放弃")
        self.reset_button.setObjectName("CatchPlain")
        self.reset_button.clicked.connect(self._abandon)
        bottom.addWidget(self.reset_button)
        self.primary = QPushButton("开始")
        self.primary.setObjectName("CatchPrimary")
        self.primary.setMinimumWidth(78)
        self.primary.clicked.connect(self._toggle)
        bottom.addWidget(self.primary)
        outer.addLayout(bottom)
        for button in [*self.level_buttons.values(), self.reset_button, self.primary]:
            # Keep the field keyboard-focused during play while allowing normal tab navigation.
            button.setAutoDefault(False)
            button.setDefault(False)

        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.setInterval(16)
        self.timer.timeout.connect(self._tick)
        self._update_phase()

    def aim(self, x: float | None) -> None:
        self._aim = x

    def _choose(self, key: str) -> None:
        if self.phase in ("running", "paused"):
            return
        self.round = CatchRound(key)
        self.phase = "ready"
        self._delivered = False
        self._update_phase()

    def _clear_controls(self) -> None:
        self._keys.clear()
        self._aim = None

    def _toggle(self) -> None:
        if self.phase == "running":
            self.pause()
        elif self.phase == "paused":
            self._resume()
        else:
            # Replay even on the same difficulty earns a fresh ID.
            self.round = CatchRound(self.round.difficulty)
            self._delivered = False
            self._stat_refreshed = -1.
            self._resume()

    def _resume(self) -> None:
        self.phase = "running"
        self._clear_controls()
        self._last_tick = time.monotonic()
        self.timer.start()
        self._update_phase()
        self.field.setFocus(Qt.FocusReason.OtherFocusReason)

    def pause(self) -> None:
        if self.phase != "running":
            return
        self.timer.stop()
        self._clear_controls()
        self.phase = "paused"
        self._update_phase()

    def _abandon(self) -> None:
        self.timer.stop()
        self._clear_controls()
        self.round = CatchRound(self.round.difficulty)
        self.phase = "ready"
        self._delivered = False
        self._update_phase()
        self.field.setFocus(Qt.FocusReason.OtherFocusReason)

    def _finish(self) -> None:
        self.timer.stop()
        self._clear_controls()
        self.phase = "finished"
        key = self.round.difficulty
        had_record = key in self.history
        previous = self.history.get(key, {"score": 0, "best_combo": 0})
        self.history[key] = {"score": max(previous["score"], self.round.score),
                             "best_combo": max(previous["best_combo"], self.round.best_combo)}
        challenge_id = CHALLENGES[key][0]
        new_challenge = self.round.challenge_achieved and challenge_id not in self.history.get("_challenges", [])
        if new_challenge:
            self.history.setdefault("_challenges", []).append(challenge_id)
        if new_challenge or not had_record or self.history[key] != previous:
            save_history(self.history_path, self.history)
        self._update_phase()
        if not self._delivered:
            self._delivered = True
            self.on_result(self.round.result())

    def _update_phase(self) -> None:
        active = self.phase in ("running", "paused")
        for key, button in self.level_buttons.items():
            button.setEnabled(not active)
            button.setChecked(key == self.round.difficulty)
        self.reset_button.setVisible(active)
        self.primary.setText({
            "ready": "开始", "running": "暂停", "paused": "继续", "finished": "再玩一局",
        }[self.phase])
        self._update_stats()
        self.field.update()

    def _update_stats(self) -> None:
        round_ = self.round
        self.time_label.setText(f"剩余 {math.ceil(round_.left):02d} 秒")
        self.score_label.setText(f"得分 {round_.score} / {round_.level.goal}")
        self.combo_label.setText(f"连击 {round_.combo}　最佳 {round_.best_combo}")
        record = self.history.get(round_.difficulty)
        self.best_label.setText(f"纪录 {record['score']}分 / {record['best_combo']}连" if record else "暂无战绩")
        cid, name, goal, target = CHALLENGES[round_.difficulty]
        value, _ = round_.challenge_progress()
        progress = f"避障 {value} 次失误" if round_.difficulty == "whirl" else f"{min(value, target)}/{target}"
        status = "已收录 ✓" if cid in self.history.get("_challenges", []) else "待收录"
        self.challenge_label.setText(f"✿ {name} · {goal} · {progress} · {status}")

    def _tick(self) -> None:
        if self.phase != "running":
            return
        now = time.monotonic()
        dt, self._last_tick = now - self._last_tick, now
        direction = int(bool(self._keys & {Qt.Key.Key_Right, Qt.Key.Key_D})) - int(
            bool(self._keys & {Qt.Key.Key_Left, Qt.Key.Key_A}))
        self.round.advance(dt, direction, self._aim)
        if self.round.done:
            self._finish()
            return
        if self.round.elapsed - self._stat_refreshed >= .09:
            self._stat_refreshed = self.round.elapsed
            self._update_stats()
        self.field.update()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        if key in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_A, Qt.Key.Key_D) and self.phase == "running":
            self._keys.add(key)
            self._aim = None
            event.accept()
        elif key == Qt.Key.Key_Space and self.focusWidget() is self.field:
            if not event.isAutoRepeat():
                self._toggle()
            event.accept()
        elif key == Qt.Key.Key_Escape and self.phase == "running":
            self.pause()
            event.accept()
        else:
            super().keyPressEvent(event)

    def keyReleaseEvent(self, event: QKeyEvent) -> None:
        if event.key() in self._keys and not event.isAutoRepeat():
            self._keys.discard(event.key())
            event.accept()
        else:
            super().keyReleaseEvent(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.field.setFocus(Qt.FocusReason.OtherFocusReason)

    def hideEvent(self, event) -> None:
        self.pause()
        super().hideEvent(event)

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.ActivationChange and not self.isActiveWindow():
            self.pause()


if __name__ == "__main__":
    from PySide6.QtWidgets import QApplication

    app = QApplication([])
    dialog = CatchGameWindow(print)
    dialog.show()
    app.exec()
