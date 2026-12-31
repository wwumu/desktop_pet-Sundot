"""Transparent, local-input-only desktop character for Sundot."""
from __future__ import annotations

import math
import random
import time
from collections import OrderedDict
from pathlib import Path
from typing import Callable
from uuid import uuid4

from social_interaction import SocialContext, SocialDirector, SOCIAL_PACING
from daily_life import CLIPS
from state import life_is_hungry

from desktop_ecology import (EpisodeDirector, NapRhythm, SPECS, V4_TRIPHASE,
                             WEATHER_RENDERERS, available_episodes, compose_episode,
                             compose_snack, triphase, visitor_phase)

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import (
    QBitmap, QColor, QFont, QFontMetrics, QGuiApplication, QImage, QPainter,
    QPainterPath, QPen, QPixmap, QRegion,
)
from PySide6.QtWidgets import QApplication, QWidget, QAbstractButton

_AA = QPainter.RenderHint.Antialiasing
_SMOOTH = QPainter.RenderHint.SmoothPixmapTransform
_WINDOW = Qt.WindowType
_ATTR = Qt.WidgetAttribute
_MOUSE = Qt.MouseButton
_SIZE = QSize(174, 184)
_CELL = QSize(192, 208)
_BG, _INK, _LINE = QColor("#fffaf0"), QColor("#493522"), QColor("#d6af73")
_ROSE, _GOLD = QColor("#f49692"), QColor("#efa93e")
_SEATED = {"sleep": (-1, 1), "feed": (-1, 2), "wave": (-1, 3),
           "pleased": (-1, 3), "curious": (-1, 4)}
_LIFE_POSES = {"read":(-1,5),"garden":(-1,6),"shop":(-1,7),"hungry":(-1,8)}
# Separate high-resolution action sequences share a foot-locked canvas; these
# are genuine authored drawings, not scaling effects or pose swaps.
_SEAT_TIMES = {
    "idle": (130,65,90,85,70,120),
    "eat": (160,160,155,240,170,230),
    "pat": (110,140,260,180,170),
    "ear": (110,115,145,190),
    "wake": (160,150,240,180,160),
    "play": (150,155,180,220,170,165),
    "read": (160,200,360,180),
    "garden": (120,150,240,190),
    "shop": (140,200,240,170),
    "hungry": (140,150,230,180),
}
for _episode_name in SPECS:
    for _phase in ("enter", "hold", "exit"):
        _SEAT_TIMES[f"episode_{_episode_name}_{_phase}"] = (150, 160, 210, 210, 170, 180)
for _side in ("left", "right"):
    _SEAT_TIMES[f"episode_visitor_{_side}"] = (180, 180, 210, 210)
    _SEAT_TIMES[f"episode_walk_{_side}"] = (95, 100, 95, 100, 95, 100, 95, 110)
_SEAT_TIMES["episode_stand"] = (150, 160, 170, 210, 170, 180)
_SEAT_TIMES["episode_sit"] = (180, 170, 210, 170, 160, 150)
_MOVEMENT_GROUPS = {"episode_walk_left", "episode_walk_right", "episode_stand", "episode_sit"}
_V4_GROUPS = set()
for _name in sorted(V4_TRIPHASE):
    for _phase in ("enter","hold","exit"):
        _key = f"episode_{_name}_{_phase}"
        _SEAT_TIMES[_key] = (190,220,260,190,210,220)
        _V4_GROUPS.add(_key)
_SEAT_TIMES["episode_sleep_turn"]=(450,500,550,440,520,480)
_V4_GROUPS.add("episode_sleep_turn")
for _name in WEATHER_RENDERERS:
    _key = "episode_" + _name
    _SEAT_TIMES[_key] = (240,260,320,270,240,250)
    _V4_GROUPS.add(_key)
# New authored groups share the existing registered canvas and 24-color-frame
# LRU. A toy never enters the choice pool unless its whole strip + prop exist.
_SOCIAL_MIN = {
    "social_ball_invite":4,"social_ball_accept":4,"social_ball_return":4,"social_ball_end":4,
    "social_butterfly_invite":4,"social_butterfly_play":3,"social_butterfly_end":3,
    "social_invite_disappointed":4,"social_refuse":4,"social_guard":4,
    "social_read_disturbed":4,"social_sleep_disturbed":4,"social_accept":4,
}
_SOCIAL_TOYS = {
    "ball":("yarn_ball","social_ball_invite","social_ball_accept","social_ball_return","social_ball_end"),
    "paper_butterfly":("paper_butterfly","social_butterfly_invite","social_accept",
                       "social_butterfly_play","social_butterfly_end"),
}
_SOCIAL_JOURNAL_BEHAVIORS=frozenset(("read","garden","tea","diary","play","groom","groom_tail",
                                    "roly_poly","fold_paper","mirror","observe","stretch"))
for _key in _SOCIAL_MIN:
    _SEAT_TIMES[_key]=(190,220,280,250,220,250)
    _V4_GROUPS.add(_key)
# V4.3: context-specific actions; do not substitute unrelated poses.
_DESKTOP43_MIN = {
    "social_read_glance":4, "social_read_pleased":4,
    "social_idle_pleased":4, "social_idle_annoyed":4,
    "episode_walk_observe_left":4, "episode_walk_observe_right":4,
}
for _key in _DESKTOP43_MIN:
    _SEAT_TIMES[_key]=(200,270,430,240)
    _V4_GROUPS.add(_key)
_MOVEMENT_GROUPS.update(("episode_walk_observe_left","episode_walk_observe_right"))
_ROWS = (
    ("blink", 0, 6, (95, 70, 90, 85, 90, 120)),
    ("run_r", 1, 8, (68,) * 8),
    ("run_l", 2, 8, (68,) * 8),
    ("wave", 3, 4, (120, 140, 220, 180)),
    ("jump", 4, 5, (105, 99, 125, 98, 140)),
    ("failed", 5, 8, (125, 115, 120, 150, 220, 155, 122, 170)),
    ("curious", 6, 6, (110, 110, 135, 230, 105, 135)),
    ("feed", 7, 6, (125, 125, 130, 130, 220, 185)),
    ("pleased", 8, 6, (110, 100, 110, 190, 220, 220)),
)
_ALIASES = {
    "idle": "blink", "happy": "wave", "pet": "pleased", "pat": "pleased",
    "ears": "curious", "ear": "curious", "flower": "pleased", "tail": "jump",
    "play": "jump", "wake": "wave", "cheer": "jump", "look": "curious",
    "eat": "feed", "snack": "feed", "cookie": "feed", "sad": "failed",
    "shy": "pleased", "blush": "pleased", "read": "pleased",
    "wait": "curious", "think": "curious", "surprise": "jump",
    "celebrate": "jump", "win": "jump", "sit": "sitting", "nap": "sleep",
    "sleeping": "sleep", "rest": "sitting",
}


def _alpha_bounds(img: QImage) -> QRect:
    if img.isNull():
        return QRect()
    if not img.hasAlphaChannel():
        return img.rect()
    mask = QBitmap.fromImage(img.createAlphaMask(Qt.ImageConversionFlag.ThresholdDither))
    rect = QRegion(mask).boundingRect()
    return rect if not rect.isEmpty() else img.rect()


_HIT_ALPHA = 24
# One threshold lookup table per bit position; translate and OR operate in
# native code instead of doing per-pixel Python/Qt calls while loading art.
_HIT_LANES = tuple(bytes(0 if a < _HIT_ALPHA else 1 << bit for a in range(256))
                   for bit in range(8))


class _FrameHitMask:
    """A full-resolution, one-bit mask; the colored frame remains untouched."""

    __slots__ = ("_width", "_height", "_stride", "_packed", "_fallback")

    def __init__(self, image: QImage):
        self._width, self._height = image.width(), image.height()
        self._packed = b""
        self._fallback = None
        alpha = image if image.format() == QImage.Format.Format_Alpha8 else image.convertToFormat(QImage.Format.Format_Alpha8)
        source = alpha.constBits()
        if source is None or alpha.size() != image.size():
            self._stride = 0
            self._fallback = image
            return
        self._stride = alpha.bytesPerLine()
        # Keep Alpha8's row stride, then pad just the end to one whole byte.
        raw = bytes(source)
        raw += b"\x00" * (-len(raw) % 8)
        bits = 0
        for offset, table in enumerate(_HIT_LANES):
            bits |= int.from_bytes(raw[offset::8].translate(table), "little")
        self._packed = bits.to_bytes(len(raw) // 8, "little")

    def width(self) -> int:
        return self._width

    def height(self) -> int:
        return self._height

    def size(self) -> QSize:
        return QSize(self._width, self._height)

    def rect(self) -> QRect:
        return QRect(0, 0, self._width, self._height)

    def sizeInBytes(self) -> int:
        return self._fallback.sizeInBytes() if self._fallback is not None else len(self._packed)

    def hit(self, x: int, y: int) -> bool:
        if self._fallback is not None:
            return self._fallback.pixelColor(x, y).alpha() >= _HIT_ALPHA
        index = y * self._stride + x
        return bool(self._packed[index >> 3] & (1 << (index & 7)))


class _FramePixmapStore:
    """Keep small atlas poses resident; decode authored PNGs when displayed.

    Registered local paths and original target sizes come only from _Art's
    startup validation. Alpha masks remain independent and always available
    for hit testing. Eviction never changes a frame's geometry or resolution.
    """
    def __init__(self, limit=24):
        self.permanent={}
        self.sources={}
        self.recent=OrderedDict()
        self.limit=limit

    def __setitem__(self,key,pixmap):
        self.permanent[key]=pixmap

    def remember(self,key,path,size):
        self.sources[key]=(Path(path),QSize(size))

    def __contains__(self,key):
        return key in self.permanent or key in self.sources

    def __len__(self):
        return len(self.permanent)+len(self.sources)

    def __getitem__(self,key):
        if key in self.permanent:
            return self.permanent[key]
        if key in self.recent:
            self.recent.move_to_end(key)
            return self.recent[key]
        path,size=self.sources[key]
        image=QImage(str(path))
        if image.isNull():
            return QPixmap()
        if image.size()!=size:
            image=image.scaled(size,Qt.AspectRatioMode.IgnoreAspectRatio,Qt.TransformationMode.SmoothTransformation)
        pm=QPixmap.fromImage(image)
        if not pm.isNull():
            self.recent[key]=pm
            while len(self.recent)>self.limit:
                self.recent.popitem(last=False)
        return pm

    def get(self,key,default=None):
        try:
            return self[key]
        except KeyError:
            return default

    def cache_info(self):
        resident=tuple(self.permanent.values())+tuple(self.recent.values())
        return {"registered":len(self),"permanent":len(self.permanent),
                "cached":len(self.recent),"limit":self.limit,
                "bytes":sum(pm.width()*pm.height()*pm.depth()//8 for pm in resident)}


class _Art:
    def __init__(self, directory: Path):
        self.images: dict[tuple[int, int], QImage | _FrameHitMask] = {}
        self.pixmaps = _FramePixmapStore()
        self.clips = {}
        sheet = QImage(str(directory / "spritesheet-extended.png"))
        if sheet.width() == 1536 and sheet.height() == 2288:
            # Include poses, not the intentionally unfilled padded atlas cells.
            for _, row, count, _ in _ROWS:
                for column in range(count):
                    self._load(sheet, row, column)
            self._load(sheet, 0, 6)
            for row in (9, 10):
                for column in range(8):
                    self._load(sheet, row, column)
        for name, row, count, durations in _ROWS:
            self.clips[name] = [
                ((row, c), durations[c], 0.0) for c in range(count)
                if (row, c) in self.images
            ]
        # Sprite coordinates never recenter independently: the illustrated
        # jump retains vertical motion and all standing frames share a floor.
        self.standing = _alpha_bounds(self.images.get((0, 6), QImage()))
        for i, path in enumerate((
            directory / "sitting.png", directory / "pet" / "sit_sleep.png",
            directory / "pet" / "sit_eat.png", directory / "pet" / "sit_happy.png",
            directory / "pet" / "sit_curious.png",
            directory / "pet" / "life_read.png", directory / "pet" / "life_garden.png",
            directory / "pet" / "life_shop.png", directory / "pet" / "life_hungry.png",
        )):
            seat = QImage(str(path))
            if seat.isNull():
                continue
            trim = _alpha_bounds(seat)
            if not trim.isEmpty():
                seat = seat.copy(trim).scaled(
                    QSize(370, 426), Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            self.images[(-1, i)] = seat
            self.pixmaps[(-1, i)] = QPixmap.fromImage(seat)
        self.seat_clips={}
        self.seat_layout={}
        self.seat_hit_layout={}
        self.seat_groups={}
        anim_dir = directory / "pet" / "anim"
        movement_pack = all(
            (anim_dir / f"episode_walk_{side}_{i}.png").is_file() or
            (anim_dir / f"episode_walk_{side}_{i:02d}.png").is_file()
            for side in ("left", "right") for i in range(4))
        for group,(action,times) in enumerate(_SEAT_TIMES.items()):
            # A partial movement pack is unused, so don't needlessly load its
            # tall canvases while falling back to the complete legacy atlas.
            if action in _MOVEMENT_GROUPS and not movement_pack:
                continue
            drawings=[]
            paths=[]
            for i in range(12):
                path=directory/"pet"/"anim"/f"{action}_{i}.png"
                if not path.is_file():
                    path=directory/"pet"/"anim"/f"{action}_{i:02d}.png"
                if not path.is_file():
                    break
                img=QImage(str(path))
                if img.isNull():
                    break
                drawings.append(img)
                paths.append(path)
            minimum = _DESKTOP43_MIN.get(action,_SOCIAL_MIN.get(action,1 if action in _V4_GROUPS and not action.startswith("episode_weather_") else 2))
            if len(drawings)<minimum or any(im.size()!=drawings[0].size() for im in drawings):
                continue
            if action=="episode_sleep_turn" and (len(drawings)<3 or drawings[0].size()!=QSize(640,640)):
                continue
            if action in _V4_GROUPS:
                valid_sizes=(QSize(480,540),QSize(480,640))
                if action.startswith(("episode_nap_","episode_roly_poly_")) or action in ("episode_sleep_turn","social_sleep_disturbed"):
                    valid_sizes+=(QSize(640,640),)
                if drawings[0].size() not in valid_sizes or any(not im.hasAlphaChannel() for im in drawings):
                    continue
            # Restrict huge source canvas uniformly for memory; all drawings
            # retain identical geometry and transparency through playback.
            target_size=drawings[0].size()
            if target_size.height()>900 or target_size.width()>700:
                target_size.scale(QSize(700,900),Qt.AspectRatioMode.KeepAspectRatio)
                drawings=[im.scaled(target_size,Qt.AspectRatioMode.IgnoreAspectRatio,Qt.TransformationMode.SmoothTransformation) for im in drawings]
            anchor=_alpha_bounds(drawings[0])
            if target_size==QSize(480,540):
                # The authored 480x540 action canvases use a common shoe
                # anchor (215,520); lock all groups to one scale and baseline.
                # Center the art bounds, retaining the tail's natural offset.
                anchor=QRect(104,26,272,494)
            elif target_size==QSize(480,640) and action in _MOVEMENT_GROUPS | _V4_GROUPS:
                # The taller authored movement sheets add 100px above the
                # seated canvas. Same pixel scale and shoe anchor, now y620.
                anchor=QRect(104,126,272,494)
            elif target_size==QSize(640,640) and (action.startswith(("episode_nap_","episode_roly_poly_")) or action in ("episode_sleep_turn","social_sleep_disturbed")):
                # Side-lying drawings may need more transparent horizontal
                # canvas, but share the same physical scale and floor.
                anchor=QRect(184,126,272,494)
            if anchor.height()<10 or anchor.width()<10:
                continue
            seq=[]
            for i,im in enumerate(drawings):
                key=(-1,20+group*12+i)
                self.images[key]=_FrameHitMask(im)
                self.pixmaps.remember(key,paths[i],target_size)
                self.seat_layout[key]=anchor
                if action in _MOVEMENT_GROUPS or (action in _V4_GROUPS and target_size.height()==640) or action.startswith("episode_nap_"):
                    # Hit zones follow the actual silhouette, not the
                    # registration rectangle (which is fixed for rendering).
                    self.seat_hit_layout[key]=_alpha_bounds(im)
                self.seat_groups[key]=action
                duration=times[0] if len(drawings)==1 else times[min(i,len(times)-1)] if len(drawings)>=len(times)-1 else times[round(i*(len(times)-1)/(len(drawings)-1))]
                seq.append((key,duration,0.0))
            self.seat_clips[action]=seq
        self.home = (0, 6) if (0, 6) in self.images else (-1, 0)
        self.ecology_visitors={}
        for species in ("bee","butterfly","ladybug","sparrow","moth","frog"):
            im=QImage(str(directory/"ecology"/(species+".png")))
            if not im.isNull():
                im=im.copy(_alpha_bounds(im)).scaled(QSize(192,192),Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation)
                self.ecology_visitors[species]=QPixmap.fromImage(im)
        self.social_props={}
        for toy,(filename,*_) in _SOCIAL_TOYS.items():
            im=QImage(str(directory/"pet"/"social"/(filename+".png")))
            if not im.isNull() and im.hasAlphaChannel():
                im=im.copy(_alpha_bounds(im))
                if not im.isNull():
                    self.social_props[toy]=(QPixmap.fromImage(im),im.convertToFormat(QImage.Format.Format_Alpha8))
        self.life_props = {}
        self.life_icons={}
        for key in ("cookie","leaf_pin","night_bow","star_clip","daisy_bow"):
            im=QImage(str(directory/"life"/(key+".png")))
            if not im.isNull():
                self.life_icons[key]=QPixmap.fromImage(im.copy(_alpha_bounds(im)))
        for name,key in (("read","book"),("garden","kettle"),("shop","sunflower")):
            im=QImage(str(directory/"garden"/(key+".png")))
            if not im.isNull():
                self.life_props[name]=QPixmap.fromImage(im.copy(_alpha_bounds(im)))
        # Small atlas images are packed after their alpha-based geometry
        # has been measured. Authored animations are already packed above.
        for frame_key,source in self.images.items():
            if isinstance(source, QImage):
                self.images[frame_key]=_FrameHitMask(source)

    def _load(self, sheet: QImage, row: int, column: int) -> None:
        key = (row, column)
        img = sheet.copy(column * _CELL.width(), row * _CELL.height(), _CELL.width(), _CELL.height())
        self.images[key] = img
        self.pixmaps[key] = QPixmap.fromImage(img)


class _Bubble(QWidget):
    """Separate click-through, non-activating speech window."""
    def __init__(self, pet: "PetWindow"):
        super().__init__(pet, _WINDOW.Tool | _WINDOW.FramelessWindowHint |
                         _WINDOW.WindowDoesNotAcceptFocus | _WINDOW.WindowTransparentForInput)
        self.pet = pet
        self.setAttribute(_ATTR.WA_TranslucentBackground)
        self.setAttribute(_ATTR.WA_ShowWithoutActivating)
        self.setAttribute(_ATTR.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._text = ""
        self._last_at = -float("inf")
        self._until = 0.0
        self._below = False
        self._anchor = 0.0
        self._font = QFont("Microsoft YaHei UI")
        self._font.setPixelSize(14)
        self._timer = QTimer(self, interval=42)
        self._timer.timeout.connect(self._tick)

    def say(self, text: str) -> None:
        text = " ".join(text.split()).strip()
        if not text or not self.pet.isVisible():
            return
        self.pet._clear_hover()
        self._last_at = time.monotonic()
        self._text = text[:139] + ("…" if len(text) > 139 else "")
        self.setAccessibleName(self._text)
        self._until = time.monotonic() + min(5.9, max(2.3, 1.4 + len(text) * 0.095))
        self.place()
        self.show()
        self.update()
        self._timer.start()

    def dismiss(self) -> None:
        self._timer.stop()
        self.hide()

    def place(self) -> None:
        screen = self.pet._get_screen(self.pet.frameGeometry().center())
        if screen is None:
            return
        area = screen.availableGeometry()
        m = QFontMetrics(self._font)
        width = min(280, max(100, m.horizontalAdvance(self._text) + 34), area.width())
        text_h = m.boundingRect(QRect(0, 0, max(35, width - 30), 180),
                               Qt.TextFlag.TextWordWrap, self._text).height()
        height = text_h + 34
        anchor = self.pet.x() + self.pet.width() // 2
        x = min(max(anchor - width // 2, area.left()), area.right() - width + 1)
        self._anchor = min(max(anchor - x, 21), width - 21)
        top = self.pet.y() + round(self.pet._scale * 13)
        self._below = top - height < area.top()
        y = self.pet.y() + self.pet.height() - 2 if self._below else top - height + 2
        y = min(max(y, area.top()), area.bottom() - height + 1)
        self.setGeometry(x, y, width, height)

    def _tick(self) -> None:
        left = self._until - time.monotonic()
        if left <= 0:
            self.dismiss()
        elif left < 0.32:
            self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(_AA)
        p.setOpacity(max(0.0, min(1.0, (self._until - time.monotonic()) / 0.30)))
        box = QRectF(2, 10 if self._below else 2, self.width() - 4, self.height() - 13)
        shape = QPainterPath()
        shape.addRoundedRect(box, 12, 12)
        tail = QPainterPath()
        y = box.top() if self._below else box.bottom()
        sign = -1 if self._below else 1
        tail.moveTo(self._anchor - 6, y - sign)
        tail.lineTo(self._anchor + 2, y + sign * 7)
        tail.lineTo(self._anchor + 7, y - sign)
        tail.closeSubpath()
        shape = shape.united(tail)
        p.setPen(QPen(_LINE, 1.3))
        p.setBrush(_BG)
        p.drawPath(shape)
        p.setPen(_INK)
        p.setFont(self._font)
        p.drawText(box.adjusted(12, 6, -12, -7),
                   Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self._text)


class _HoverStatus(QWidget):
    """Small click-through state label, never a speech/action request."""
    def __init__(self, pet):
        super().__init__(pet, _WINDOW.Tool | _WINDOW.FramelessWindowHint |
                         _WINDOW.WindowDoesNotAcceptFocus | _WINDOW.WindowTransparentForInput)
        self.pet=pet
        self.setAttribute(_ATTR.WA_TranslucentBackground)
        self.setAttribute(_ATTR.WA_ShowWithoutActivating)
        self.setAttribute(_ATTR.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._font=QFont("Microsoft YaHei UI")
        self._font.setPixelSize(12)
        self._text=""

    def show_status(self,text):
        if not text:
            self.hide()
            return
        if text!=self._text or not self.isVisible():
            self._text=text
            self.setAccessibleName(text)
            self.place()
            self.show()
            self.update()

    def place(self):
        screen=self.pet._get_screen(self.pet.frameGeometry().center())
        if screen is None:
            return
        area=screen.availableGeometry()
        width=min(area.width(),max(86,QFontMetrics(self._font).horizontalAdvance(self._text)+24))
        height=27
        x=min(max(self.pet.x()+self.pet.width()//2-width//2,area.left()),area.right()-width+1)
        y=self.pet.y()-height-4
        if y<area.top():
            y=self.pet.y()+self.pet.height()+4
        self.setGeometry(x,min(max(y,area.top()),area.bottom()-height+1),width,height)

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(_AA)
        box=QRectF(1,1,self.width()-2,self.height()-2)
        p.setPen(QPen(_LINE,1.))
        p.setBrush(_BG)
        p.drawRoundedRect(box,9,9)
        p.setFont(self._font)
        p.setPen(_INK)
        p.drawText(box.adjusted(9,0,-9,0),Qt.AlignmentFlag.AlignCenter,self._text)


class _QuickButton(QAbstractButton):
    def __init__(self, action, title, parent):
        super().__init__(parent)
        self.action, self.title = action, title
        self.setAccessibleName(title)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)

    def paintEvent(self, event):
        p=QPainter(self); p.setRenderHint(_AA)
        active=self.underMouse() or self.isDown()
        p.setPen(QPen(QColor("#cab17e" if active else "#e3d4b0"),1.0))
        p.setBrush(QColor("#f8ebbb" if active else "#fff7e5"))
        p.drawRoundedRect(QRectF(1,1,self.width()-2,self.height()-2),9,9)
        p.save()
        p.translate(self.width()/2,17.0)
        p.setPen(Qt.PenStyle.NoPen)
        if self.action=="pat":
            heart=QPainterPath(QPointF(0,9))
            heart.cubicTo(-22,-3,-8,-15,0,-5)
            heart.cubicTo(8,-15,22,-3,0,9)
            p.setBrush(QColor("#e89589"));p.drawPath(heart)
            p.setBrush(QColor("#ffe1c4"));p.drawEllipse(QRectF(-8,-8,4,4))
        elif self.action=="feed":
            art=self.parent().pet._art.life_icons.get("cookie")
            if art and not art.isNull():
                p.setRenderHint(_SMOOTH)
                p.drawPixmap(QRectF(-12,-12,24,24),art,QRectF(art.rect()))
            else:
                p.setBrush(QColor("#c98b4a"));p.drawEllipse(QRectF(-11,-11,22,22))
                p.setBrush(QColor("#edc280"));p.drawEllipse(QRectF(-9,-10,18,19))
                p.setBrush(QColor("#9a603b"))
                for x,y in ((-4,-4),(4,-6),(2,2),(-5,5),(5,6)):
                    p.drawEllipse(QRectF(x-1.3,y-1.1,2.6,2.2))
        elif self.action=="play":
            p.setPen(QPen(QColor("#96865c"),2.4,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap))
            p.drawLine(QPointF(-11,10),QPointF(3,-8))
            p.setPen(Qt.PenStyle.NoPen);p.setBrush(QColor("#9aab77"))
            p.drawEllipse(QRectF(4,-10,7,12));p.setBrush(QColor("#e6ac74"))
            p.drawEllipse(QRectF(-1,-13,7,10));p.setBrush(QColor("#e8ad91"))
            p.drawEllipse(QRectF(3,-5,10,5))
        else:
            p.setBrush(QColor("#f0c173"))
            for i in range(8):
                p.save();p.rotate(i*45);p.drawEllipse(QRectF(-3,-13,6,8));p.restore()
            p.setBrush(QColor("#d19c52"));p.drawEllipse(QRectF(-8,-8,16,16))
            p.setBrush(QColor("#6f4d2f"))
            p.drawEllipse(QRectF(-3,-3,2,2));p.drawEllipse(QRectF(1,-3,2,2))
            p.setPen(QPen(QColor("#6f4d2f"),1.0))
            p.drawArc(QRectF(-3,0,6,4),180*16,180*16)
        p.restore()
        font=QFont("Microsoft YaHei UI");font.setPixelSize(11)
        p.setFont(font);p.setPen(_INK)
        p.drawText(QRectF(0,self.height()-20,self.width(),18),Qt.AlignmentFlag.AlignCenter,self.title)


class _QuickPanel(QWidget):
    """A deliberately opened, temporary action strip; never tracks desktop input."""
    def __init__(self, pet):
        super().__init__(pet,_WINDOW.Tool | _WINDOW.FramelessWindowHint | _WINDOW.WindowDoesNotAcceptFocus)
        self.pet = pet
        self.setWindowTitle("Sundot 的小动作")
        self.setAttribute(_ATTR.WA_TranslucentBackground)
        self.setAttribute(_ATTR.WA_ShowWithoutActivating)
        self.setFixedSize(238,62)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._timeout=QTimer(self,singleShot=True)
        self._timeout.timeout.connect(self.dismiss)
        for i,(action,title) in enumerate((("pat","摸摸头"),("feed","给零食"),("play","陪她玩"),("hello","打招呼"))):
            btn=_QuickButton(action,title,self)
            btn.setGeometry(5+i*57,6,56,50)
            btn.clicked.connect(lambda checked=False,a=action:self.activate(a))
            if action=="feed":
                self.feed_button=btn

    def refresh_food(self):
        stocked=self.pet._life_has_food
        self.feed_button.title="给零食" if stocked else "零食篮空"
        self.feed_button.setAccessibleName(self.feed_button.title)
        self.feed_button.setEnabled(stocked)
        self.feed_button.update()

    def activate(self,action):
        self.dismiss()
        self.pet._user_activity=time.monotonic()
        if action=="play" and self.pet._life_social and "ball" in self.pet.social_available():
            self.pet.start_social_play("ball")
            return
        if self.pet.is_sleeping() and action=="hello":
            action="wake" if self.pet._life_activity!="nap" else "nap_touch"
        self.pet._emit(action)

    def dismiss(self):
        self._timeout.stop()
        self.hide()

    def open(self):
        if not self.pet.isVisible():
            return
        self.refresh_food()
        self.place()
        self.show()
        self._timeout.start(8000)

    def place(self):
        screen=self.pet._get_screen(self.pet.frameGeometry().center())
        if screen is None:
            return
        r=screen.availableGeometry()
        x=min(max(self.pet.frameGeometry().center().x()-self.width()//2,r.left()),r.right()-self.width()+1)
        y=self.pet.y()-self.height()+10
        if y<r.top():
            y=min(r.bottom()-self.height()+1,self.pet.y()+self.pet.height())
        self.move(x,y)

    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(_AA)
        p.setPen(QPen(QColor("#b99a69"),1.1));p.setBrush(QColor("#faefd2"))
        p.drawRoundedRect(QRectF(1,1,self.width()-3,self.height()-3),13,13)


class _VisitorLayer(QWidget):
    """Input-transparent artwork within the existing pet rectangle.

    A separate Tool layer keeps the original sprite's native input shape
    unchanged. Visitors are visual company only and cannot be clicked.
    """
    def __init__(self, pet):
        flags=(_WINDOW.Tool | _WINDOW.FramelessWindowHint |
               _WINDOW.WindowDoesNotAcceptFocus | _WINDOW.WindowTransparentForInput)
        super().__init__(pet,flags)
        self.pet=pet
        self.setWindowTitle("Sundot · 小访客")
        self.setAttribute(_ATTR.WA_TranslucentBackground)
        self.setAttribute(_ATTR.WA_ShowWithoutActivating)
        self.setAttribute(_ATTR.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.species=""
        self.started=0.
        self.duration=0.
        self.side=1
        self._timer=QTimer(self,interval=75)
        self._timer.timeout.connect(self._tick)

    def active(self):
        return bool(self.species) and self.isVisible()

    def arrive(self,species,duration):
        self.dismiss()
        self.species,self.duration=species,float(duration)
        self.started=time.monotonic()
        self.side=random.choice((-1,1))
        self.setGeometry(self.pet.frameGeometry())
        self.show()
        self.pet._visit_pose(self.side, 0., self.duration)
        self._timer.start()
        self.update()

    def dismiss(self, *, finished=False):
        had_guest = self.species
        self._timer.stop()
        self.species=""
        self.hide()
        if had_guest:
            self.pet._end_visit_pose(finished=finished,species=had_guest)

    def _tick(self):
        elapsed = time.monotonic() - self.started
        if not self.species or not self.pet._visitor_allowed():
            self.dismiss()
            return
        if elapsed >= self.duration:
            self.dismiss(finished=True)
            return
        # One clock controls both the transparent guest and the pet's gaze.
        # No ordinary clip is started: that would veto the guest itself.
        self.pet._visit_pose(self.side, elapsed, self.duration)
        self.update()

    def paintEvent(self,event):
        pm=self.pet._art.ecology_visitors.get(self.species)
        if not pm or pm.isNull() or self.duration<=0:
            return
        t=max(0.,time.monotonic()-self.started)
        a=min(1.,t/.8,max(0.,(self.duration-t)/.85))
        if a<=0:
            return
        p=QPainter(self);p.setRenderHint(_AA);p.setRenderHint(_SMOOTH)
        p.scale(self.pet._scale,self.pet._scale);p.setOpacity(a)
        # Paths deliberately stay in the two empty side gutters; the
        # illustrated catgirl remains unobscured and the top-level geometry
        # never reaches beyond the original pet.
        flight=self.species in ("bee","butterfly","moth")
        width={"bee":19,"butterfly":26,"moth":24,"ladybug":13,
               "sparrow":27,"frog":25}.get(self.species,22)
        height=width*pm.height()/max(1,pm.width())
        if height>31:
            width*=31/height;height=31
        if flight:
            cx=(24 if self.side<0 else 150)+self.side*5*math.sin(t*.93)
            cy=51+19*math.sin(t*.66+.5)
            angle=self.side*6*math.sin(t*1.5)
        elif self.species=="ladybug":
            cx=(34 if self.side<0 else 142)+4*math.sin(t*.8);cy=132+8*math.sin(t*.58)
            angle=3*math.sin(t*.6)
        else:
            cx=(26 if self.side<0 else 147)+5*math.sin(t*.75)
            hop=max(0.,math.sin(t*1.25))**5*(6 if self.species=="sparrow" else 3)
            cy=176-height/2-hop;angle=0.
            p.setPen(Qt.PenStyle.NoPen);p.setBrush(QColor(91,68,47,33))
            p.drawEllipse(QRectF(cx-width*.42,175,width*.84,4))
        # Account for picture aspect and edge clipping at all user scales.
        cx=min(174-width/2-3,max(width/2+3,cx))
        cy=min(184-height/2-3,max(height/2+3,cy))
        p.save();p.translate(cx,cy);p.rotate(angle)
        p.drawPixmap(QRectF(-width/2,-height/2,width,height),pm,QRectF(pm.rect()))
        p.restore()


class _DeskPropLayer(QWidget):
    """A small, non-activating decorative scene independent of pet movement.

    Original garden sprites share the same square registration, so the pot
    remains the same size and stays rooted as its real flower stage changes.
    """
    def __init__(self, pet, directory: Path):
        flags=(_WINDOW.Tool | _WINDOW.FramelessWindowHint |
               _WINDOW.WindowDoesNotAcceptFocus | _WINDOW.WindowTransparentForInput)
        super().__init__(pet, flags)
        self.setWindowTitle("Sundot · 桌角小花盆")
        self.setAttribute(_ATTR.WA_TranslucentBackground)
        self.setAttribute(_ATTR.WA_ShowWithoutActivating)
        self.setAttribute(_ATTR.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.poses=tuple(QPixmap(str(directory/"garden"/(key+".png"))) for key in
                         ("pot_empty","pot_sprout","pot_bud","sunflower"))
        self.stage=0

    def available(self):
        return len(self.poses)==4 and all(not pm.isNull() for pm in self.poses)

    def arrange(self, rect: QRect, stage: int):
        if self.geometry()!=rect:
            self.setGeometry(rect)
        if self.stage!=stage or not self.isVisible():
            self.stage=stage
            self.update()
        if not self.isVisible():
            self.show()

    def paintEvent(self, event):
        if self.available():
            pm=self.poses[self.stage]
            p=QPainter(self)
            p.setRenderHint(_SMOOTH)
            p.drawPixmap(QRectF(self.rect()), pm, QRectF(pm.rect()))


class PetWindow(QWidget):
    """A draggable sprite; the application owns menus, saves and game rules."""

    def __init__(self, assets_path: Path, settings: dict,
                 on_action: Callable[[str], None], on_menu: Callable[[QPoint], None],
                 on_position: Callable[[int, int], None], *, daily=None, on_journal=None, on_social_complete=None):
        super().__init__(None)
        self._on_action = on_action
        self._on_menu = on_menu
        self._on_position = on_position
        self._on_journal=on_journal
        self._on_social_complete=on_social_complete
        self._scale = 1.0
        self._top = True
        self._quiet = False
        self._user_activity = time.monotonic()
        self._next_caper = self._user_activity + random.uniform(360,720)
        self._last_edge = -9999.0
        self._next_seated_glance = 0.0
        self._art = _Art(Path(assets_path))
        self._life_social=bool(settings.get("life_social",True))
        self._life_invites=bool(settings.get("life_invites",True))
        first,interval,limit=SOCIAL_PACING.get(settings.get("life_frequency","normal"),SOCIAL_PACING["normal"])
        self._social=SocialDirector(available=self.social_available(),
            budget=daily.social_budget() if daily and hasattr(daily,"social_budget") else None,
            first_delay=first,interval=interval,day_limit=limit,session_limit=limit)
        self._social_profile=settings.get("life_frequency","normal")
        self._social_stage=None
        self._social_clip_phase=None
        self._social_toy=None
        self._social_token=None
        self._social_offer_event=None
        self._social_completion=None
        self._social_round=0
        self._social_prop_visible=False
        self._social_prop_center=QPointF()
        self._social_ball_wait=QPointF(110,380)
        self._social_round_centers=[]
        self._social_menu_open=False
        self._social_touch_capture=None
        self._social_touch_event=None
        self._social_toy_press=None
        self._social_read_resume=False
        self._episode_journal_id=None
        self._episode_scene_spoke=False
        self._read_reply_frames=0
        self._scene_line_text=""
        self._scene_line_last=""
        self._scene_line_due=0.
        self._wander_look_range=None
        self._wander_spoke=False
        self._frame = self._art.home
        self._offset = 0.0
        self._rest = "standing"
        self._ambient_callback = False
        self._active_action = ""
        self._hold_triggered = False
        self._clip: list[tuple[tuple[int, int], int, float]] = []
        self._clip_presentation: str | None = None
        self._clip_index = 0
        self._repeat = False
        self._leave_after_clip: str | None = None
        self._glance: tuple[int, int] | None = None
        self._press: QPoint | None = None
        self._start_pos = QPoint()
        self._dragging = False
        self._drag_facing = 1
        self._drag_screen = None
        self._last_drag_global = QPoint()
        self._spark_started = 0.0
        self._spark_kind = ""
        self._dream_phase = 0
        self._nap_until = 0.0
        self._next_sleep_motion = float("inf")
        self._daily = daily
        self._life_routine = bool(settings.get("life_routine", True))
        self._nap_rhythm = NapRhythm(routine=daily, routine_enabled=lambda: self._life_routine)
        initial_pref = settings.get("life_preference", "natural")
        self._nap_not_before = self._nap_rhythm.next_awake_check(initial_pref, now=self._user_activity)
        self._life_activity = None
        self._next_activity_motion = float("inf")
        self._last_shopwrap = False
        self._last_read_funny = False
        self._nap_turn_played = False
        self._life_wearable = None
        self._life_hungry = False
        self._life_has_food = True
        self._life_bubbles = True
        self._life_auto = True
        self._life_wander = False
        self._life_desk_prop = False
        self._desk_flower_stage = 0
        self._prop_use_range = None
        self._scene_positions = None
        self._weather_tags=()
        self._weather_line_pending=None
        self._weather_line_spec=None
        self._weather_line_text=""
        self._life_frequency = "normal"
        self._life_visitors = True
        self._life_preference = initial_pref if initial_pref in ("natural", "read", "garden", "nap") else "natural"
        self._visitor_eligible = ()
        self._visitor_known = set()
        self._visitor_initialized=False
        self._visitor_pose_phase = None
        self._visitor_due=float("inf")
        self._priority_visitor=None
        self._direct_until = 0.0
        self._ambient_pending = None
        self._ambient_events = []
        self._episode_director = EpisodeDirector(daily=daily)
        self._seen_visual_receipts = []
        self._episode_id = None
        self._scene_blocked = False
        self._settling_until = 0.
        self._wandering = False
        self._wander_start = QPoint()
        self._wander_target = QPoint()
        self._wander_home = QPoint()
        self._wander_enter_len = 0
        self._wander_out_len = 0
        self._wander_back_len = 0
        self._wander_screen = None
        self.setWindowTitle("Sundot · 桌面小猫")
        self.setAccessibleName("Sundot。左键互动或拖动，右键打开菜单。")
        self.setObjectName("SundotDesktopPet")
        self.setWindowFlags(self._flags())
        self.setAttribute(_ATTR.WA_TranslucentBackground)
        self.setAttribute(_ATTR.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)

        self._frame_timer = QTimer(self, singleShot=True)
        self._frame_timer.timeout.connect(self._advance_frame)
        self._idle_timer = QTimer(self, singleShot=True)
        self._idle_timer.timeout.connect(self._idle_step)
        self._spark_timer = QTimer(self, interval=42)
        self._spark_timer.timeout.connect(self._spark_tick)
        self._bubble = _Bubble(self)
        self._hover_status = _HoverStatus(self)
        self._hover_point = None
        self._hover_moved_at = float('-inf')
        self._hover_seen = False
        self._hover_timer = QTimer(self,singleShot=True)
        self._hover_timer.timeout.connect(self._hover_timeout)
        self._quick = _QuickPanel(self)
        self._visitor_layer = _VisitorLayer(self)
        self._desk_prop = _DeskPropLayer(self, Path(assets_path))
        self._hold_timer = QTimer(self,singleShot=True)
        self._hold_timer.timeout.connect(self._held)
        self._ambient_timer = QTimer(self,singleShot=True)
        self._ambient_timer.timeout.connect(self._try_ambient)
        self.apply_settings(settings)
        pos = settings.get("position")
        if (isinstance(pos, (tuple, list)) and len(pos) == 2
                and all(isinstance(c, (int, float)) and math.isfinite(c) and abs(c) < 100_000 for c in pos)):
            self.move(self._bounded(QPoint(int(pos[0]), int(pos[1]))))
        else:
            self._reset(notify=False)
        self._home_anchor = QPoint(self.pos())
        app = QGuiApplication.instance()
        if app is not None:
            app.screenAdded.connect(self._screen_added)
            app.screenRemoved.connect(self._layout_changed)
            for screen in app.screens():
                screen.availableGeometryChanged.connect(self._layout_changed)
        self._ready = True

    # ----- V4.2: bounded local social scenes; the director owns acceptance.
    def social_available(self) -> tuple[str,...]:
        return tuple(toy for toy,(_file,*groups) in _SOCIAL_TOYS.items()
                     if toy in self._art.social_props
                     and all(len(self._art.seat_clips.get(g,()))>=_SOCIAL_MIN[g] for g in groups))

    def social_is_active(self) -> bool:
        return bool(self._social.active or self._social_stage)

    def social_invite(self):
        invite=self._social.invitation
        return invite if invite and invite.shown and self._social_stage=="invite_wait" else None

    def social_menu_session(self):
        invite=self.social_invite()
        if invite:
            return invite
        if self._social.play and self._social_stage=="play_wait":
            return self._social.play
        return None

    def social_public_context(self) -> dict:
        mood=self._social.mood()
        result={}
        if self.isVisible() and mood is not None and self._life_social:
            result["mood"]=mood.kind
        if self.isVisible() and self._social.play and self._social_stage in ("play_enter","play_wait","round"):
            result["current_toy"]=self._social.play.toy
        return result

    def is_showing_meal(self) -> bool:
        """Playback from a real, already settled meal, not a background job."""
        return bool(self._clip and self._clip_presentation == 'meal')

    @staticmethod
    def _is_meal_receipt(receipt) -> bool:
        return bool(receipt and receipt.get('ok') is True and
                    receipt.get('event') in ('feed', 'auto_eat') and
                    receipt.get('food_id') in ('cookie', 'seed', 'cake'))

    def _social_context(self, *, explicit_menu=False, priority=False):
        group=self._art.seat_groups.get(self._frame,"")
        replying=bool(self._clip and self._clip_index<self._read_reply_frames)
        stage="reply" if replying or group.startswith("social_read_") else ("hold" if (group.endswith("_hold") or group in ("read","garden","shop","eat")) else "idle")
        # A real receipt currently displayed takes priority over the
        # parallel job timer; jobs otherwise outrank generic animation.
        if self.is_showing_meal():
            busy="eat"
        elif self._life_activity=="nap":
            busy="nap"
        elif self.is_sleeping():
            busy="sleep"
        elif self._life_activity in ("read","garden","shop"):
            busy=self._life_activity
        elif self._visitor_layer.active():
            busy="visitor"
        elif self._episode_id in WEATHER_RENDERERS:
            busy="weather"
        elif self._social_stage is not None:
            busy="social" if self._social_stage!="emotion" else "other"
            stage=self._social_stage
        elif self._episode_id in ("read","garden","play") and stage in ("hold","reply"):
            busy=self._episode_id
        elif ((self._clip and self._clip_presentation != 'pointer_glance' and
               group!="idle" and self._frame[0]!=0) or self._wandering or self._episode_id is not None):
            busy="other"
        else:
            busy="idle"
        # A deliberately opened menu may answer the single shown invitation.
        # No other panel can silently preserve/accept one.
        menu_allowed=explicit_menu or (self._social_menu_open and self.social_menu_session() is not None)
        return SocialContext(
            visible=self.isVisible(),enabled=self._life_social,quiet=self._quiet,
            blocked=(self._scene_blocked and not menu_allowed) or self._quick.isVisible(),
            dragging=self._dragging,holding=self._press is not None and self._social_toy_press is None and not explicit_menu,
            priority=bool(priority or self._life_hungry or self._ambient_events),
            busy=busy,stage=stage,
        )

    def _social_busy_snapshot(self):
        """Capture what was really on the desktop before an ordinary press."""
        ctx=self._social_context()
        # A completed food visual is a genuine receipt already settled. A
        # touch may express annoyance, never skip or re-execute its inventory.
        ctx=SocialContext(visible=ctx.visible,enabled=ctx.enabled,quiet=ctx.quiet,
            blocked=ctx.blocked,dragging=False,holding=False,
            priority=bool(self._ambient_events) and ctx.busy!="eat",
            busy=ctx.busy,stage=ctx.stage)
        return ctx

    def _cancel_social(self, reason="neutral", *, reset_clip=True):
        if not hasattr(self,"_social"):
            return
        stale_afterglow=(reset_clip and not self._clip and not self._press and not self._dragging
                         and reason=="panel" and (self._visible_idle_mood() is not None or
                         self._art.seat_groups.get(self._frame, "").startswith("social_idle_")))
        self._social.cancel(reason)
        had_scene=self._social_stage is not None
        was_clip=self._social_clip_phase is not None
        self._social_stage=None
        self._social_clip_phase=None
        self._social_toy=None
        self._social_token=None
        self._social_offer_event=None
        self._social_completion=None
        self._social_round=0
        self._social_prop_visible=False
        self._social_ball_wait=QPointF(110,380)
        self._social_round_centers=[]
        self._social_toy_press=None
        self._social_menu_open=False
        if had_scene:
            if self._bubble.isVisible():
                self._bubble.dismiss()
            if reset_clip and (was_clip or not self._clip):
                self._leave_after_clip=None
                self._start_clip([])
            self._sync_desk_prop()
            self.update()
        elif stale_afterglow:
            self._return_to_rest()

    def _social_line(self,event):
        if event and event.line and self._life_bubbles and not self._quiet and self.isVisible():
            self._bubble.say(event.line)

    def _dismiss_scene_line(self):
        # Contextual speech ends on a cancelled scene. A newer explicit
        # answer or real economic receipt is not this bubble.
        if self._scene_line_text and self._bubble._text==self._scene_line_text:
            self._bubble.dismiss()
        self._scene_line_text=""

    def _say_scene_line(self, options, *, chance=.8):
        now=time.monotonic()
        if (not self.isVisible() or not self._life_auto or not self._life_bubbles
                or self._quiet or self._scene_blocked or self._life_hungry
                or self._press is not None or self._dragging or self._ambient_events
                or self._ambient_pending is not None or self._quick.isVisible()
                or self._bubble.isVisible() or now<self._direct_until
                or now<self._scene_line_due or now-self._bubble._last_at<18.):
            return
        if random.random()>=chance:
            return
        lines=[x for x in options if x!=self._scene_line_last] or list(options)
        if not lines:
            return
        self._scene_line_last=self._scene_line_text=random.choice(lines)
        self._scene_line_due=now+{"lively":35.,"quiet":75.}.get(self._life_frequency,50.)
        self._bubble.say(self._scene_line_text)

    def _visible_idle_mood(self):
        if (not self._life_social or self._quiet or self._life_activity or
                self._life_hungry or self._scene_blocked or self._rest!="sitting"
                or self._dragging or self._press is not None or self.social_is_active()):
            return None
        mood=self._social.mood()
        if not mood or mood.kind not in ("pleased","playful","annoyed","disappointed"):
            return None
        # A sustained short after-effect, then the ordinary idle posture.
        # The softer conversational mood can still decay naturally; it
        # never holds back eating, jobs, or a scheduled quiet nap.
        seconds=18. if mood.kind in ("pleased","playful") else 12.
        return mood if time.monotonic()-mood.started_at<seconds else None

    def _social_pose(self,name):
        seq=self._art.seat_clips.get(name,())
        return list(seq) if name in _SOCIAL_MIN and len(seq)>=_SOCIAL_MIN[name] else []

    def _social_toy_wait_center(self):
        # Registered original drawing coordinates; this is a local visual
        # layer inside the existing pet window, not a new input window.
        return QPointF(self._social_ball_wait) if self._social_toy=="ball" else QPointF(70,237)

    def _social_toy_hand_center(self):
        return QPointF(215,305) if self._social_toy=="ball" else QPointF(105,235)

    def _social_rect(self) -> QRectF:
        if not self._social_prop_visible or self._social_toy not in self._art.social_props:
            return QRectF()
        pm,_mask=self._art.social_props[self._social_toy]
        im=self._art.images.get(self._frame)
        if im is None or im.width()!=480 or im.height()!=540:
            return QRectF()
        target=self._target()
        # Same transform as the original artwork, no character rescaling.
        ratio=min(76/max(1,pm.width()),76/max(1,pm.height()))
        w,h=pm.width()*ratio,pm.height()*ratio
        center=self._social_prop_center
        kx,ky=target.width()/im.width(),target.height()/im.height()
        return QRectF(target.x()+(center.x()-w/2)*kx,target.y()+(center.y()-h/2)*ky,w*kx,h*ky)

    def _social_hit(self,point: QPointF, *, ready_only=True) -> bool:
        if ready_only and self._social_stage not in ("invite_wait","play_wait"):
            return False
        rect=self._social_rect()
        if rect.isEmpty() or not rect.contains(point):
            return False
        _pm,mask=self._art.social_props[self._social_toy]
        x=min(mask.width()-1,max(0,int((point.x()-rect.x())/rect.width()*mask.width())))
        y=min(mask.height()-1,max(0,int((point.y()-rect.y())/rect.height()*mask.height())))
        return mask.pixelColor(x,y).alpha()>=24

    def _social_frame_prop(self):
        phase=self._social_clip_phase
        group=self._art.seat_groups.get(self._frame,"")
        if not phase or self._social_toy is None:
            return
        waiting=self._social_toy_wait_center()
        hand=self._social_toy_hand_center()
        self._social_prop_center=waiting
        self._social_prop_visible=False
        if phase in ("invite_enter","manual_enter"):
            # Last frame of authored placement has empty hands. All earlier
            # frames depict the held toy themselves; never draw two copies.
            self._social_prop_visible=self._clip_index==len(self._clip)-1
        elif phase=="play_enter":
            self._social_prop_visible=True
        elif phase=="round":
            self._social_prop_visible=True
            # Registered by the actual drawings: ball arrives between
            # her palms, then is pushed back; paper butterfly follows the
            # extended fingertip before settling near the waiting hand.
            # These source coordinates preserve the character's own scale.
            if self._social_toy=="ball" and len(self._social_round_centers)==len(self._clip):
                self._social_prop_center=QPointF(self._social_round_centers[self._clip_index])
            else:
                centers=((110,380),(215,306),(105,326),(110,380)) if self._social_toy=="ball" else ((70,237),(110,257),(70,237))
                self._social_prop_center=QPointF(*centers[min(self._clip_index,len(centers)-1)])
        elif phase=="end":
            # First drawing brings the separate prop back; subsequent
            # drawings actually hold/put it away and must not double it.
            self._social_prop_visible=self._clip_index==0 and group.endswith("_end")
            self._social_prop_center=hand

    def _social_play_clip(self,group,phase):
        seq=self._social_pose(group)
        if not seq:
            self._cancel_social("asset")
            return False
        if phase=="round" and group=="social_ball_return" and len(seq)==4:
            # A real toy moves from the visible previous location to her
            # hands and back. Use the same renderer and actual authored
            # catching/pushing poses, with smaller prop steps between them.
            origin=QPointF(self._social_ball_wait)
            destination=QPointF(*(random.choice(((88,402),(132,385),(102,418)))))
            if abs(origin.x()-destination.x())+abs(origin.y()-destination.y())<16:
                destination=QPointF(132,385) if origin.x()<110 else QPointF(88,402)
            targets=[QPointF(190,316),self._social_toy_hand_center(),QPointF(102,320),destination]
            moving=[]; centers=[]
            for index,(frame,_,offset) in enumerate(seq):
                steps=5
                for i in range(1,steps+1):
                    t=i/steps
                    centers.append(origin+(targets[index]-origin)*t)
                    moving.append((frame,65 if index!=1 else 85,offset))
                origin=targets[index]
            # Hold the catch and the delivered ball, without artificial new
            # rounds or a second independently timed animator.
            moving.insert(10,(seq[1][0],260,0.))
            centers.insert(10,QPointF(targets[1]))
            moving.append((seq[-1][0],260,0.))
            centers.append(QPointF(destination))
            self._social_round_centers=centers
            self._social_ball_wait=destination
            seq=moving
        self._social_stage=phase
        self._rest="sitting"
        self._glance=None
        self._leave_after_clip=None
        self._start_clip(seq,social_phase=phase)
        self._idle_timer.start(900)
        return True

    def _social_wait(self, *, inviting):
        self._social_stage="invite_wait" if inviting else "play_wait"
        self._social_clip_phase=None
        self._social_prop_center=self._social_toy_wait_center()
        self._social_prop_visible=True
        # Paint the actually registered prop and hit region before confirming
        # that an invitation has been seen. No budget for missing content.
        rect=self._social_rect()
        if rect.isEmpty() or not QRectF(self.rect()).contains(rect) or not self.isVisible():
            self._cancel_social("asset")
            return
        self.repaint()
        if inviting:
            event=self._social_offer_event
            if not event or not self._social.confirm_shown(event.token,self._social_context()):
                self._cancel_social("invite_not_shown")
                return
            if self._daily is not None and hasattr(self._daily,"record_social_budget"):
                self._daily.record_social_budget(self._social.budget_snapshot())
            if self._life_bubbles and not self._quiet:
                name="毛线球" if self._social_toy=="ball" else "纸蝴蝶"
                self._bubble.say(f"{event.line} 点{name}就一起玩，右键也可以选稍后。")
        self._idle_timer.start(900)

    def _social_start_event(self,event, *, manual=False):
        if not event or event.toy not in self.social_available():
            self._cancel_social("asset")
            return False
        self._social_toy,self._social_token=event.toy,event.token
        self._social_ball_wait=QPointF(110,380)
        self._social_round_centers=[]
        _file,invite,accept,_round,_end=_SOCIAL_TOYS[event.toy]
        if event.kind=="invite":
            self._social_offer_event=event
            self._social_prop_visible=False
            return self._social_play_clip(invite,"invite_enter")
        if event.kind=="accepted":
            self._social_offer_event=None
            self._bubble.dismiss()
            if self._life_bubbles and not self._quiet:
                name="毛线球" if event.toy=="ball" else "纸蝴蝶"
                self._bubble.say(f"{event.line} 等我准备好后点{name}，玩{event.rounds}轮。".strip())
            return self._social_play_clip(invite if manual else accept,
                                         "manual_enter" if manual else "play_enter")
        return False

    def _social_finish_event(self,event):
        if event is None:
            return
        if event.kind=="cancelled":
            # An interruption/suspend/unknown visibility is neutral. Do NOT
            # turn an unobserved invitation into blame or an alleged result.
            self._cancel_social(event.reason or "neutral")
            return
        if event.kind not in ("later","declined","timeout","completed"):
            return
        self._social_menu_open=False
        self._bubble.dismiss()
        self._social_completion=event if event.kind=="completed" else None
        self._social_offer_event=None
        self._social_toy=event.toy
        end=self._social_pose(_SOCIAL_TOYS[event.toy][-1]) if event.toy in _SOCIAL_TOYS else []
        if event.emotion=="disappointed":
            end+=self._social_pose("social_invite_disappointed")
        elif event.kind=="declined" and event.emotion=="annoyed":
            end+=self._social_pose("social_refuse")
        if not end:
            self._cancel_social("asset")
            return
        self._social_stage="end"
        self._rest="sitting"
        self._social_line(event)
        self._start_clip(end,social_phase="end")
        self._idle_timer.start(900)

    def _social_finished_clip(self,phase):
        if phase=="invite_enter":
            self._social_wait(inviting=True)
            return True
        if phase in ("manual_enter","play_enter"):
            self._social_wait(inviting=False)
            return True
        if phase=="round":
            event=self._social.round_completed(self._social_token,self._social_round,self._social_context())
            if event and event.kind=="round":
                self._social_wait(inviting=False)
                self._social_line(event)
            elif event and event.kind=="completed":
                self._social_finish_event(event)
            else:
                self._social_finish_event(event)
                if self._social_stage=="round":
                    self._cancel_social("neutral")
            return True
        if phase=="end":
            completed=self._social_completion
            self._social_stage=None
            self._social_prop_visible=False
            self._social_completion=None
            self._social_toy=None
            self._social_token=None
            self._social_round=0
            self._social_ball_wait=QPointF(110,380)
            self._social_round_centers=[]
            self._settling_until=max(self._settling_until,time.monotonic()+12.)
            self._sync_desk_prop()
            if completed is not None and self._on_social_complete:
                # The final successful round AND visible put-away sequence
                # both ran. Exactly one real virtual-play receipt.
                self._on_social_complete(completed.toy,completed.token)
            return False
        if phase=="emotion":
            self._social_stage=None
            self._sync_desk_prop()
            return False
        return False

    def _social_tick(self, *, allow_offer=False):
        now=time.monotonic()
        if self._social_menu_open and self.social_menu_session() and now>=self.social_menu_session().deadline:
            self._cancel_social("panel")
            return False
        ctx=self._social_context(priority=(not allow_offer or not self._life_invites) and not self.social_is_active())
        weights=(self._daily.social_weights() if self._life_routine and self._daily is not None
                 and hasattr(self._daily,"social_weights") else None)
        event=self._social.tick(ctx,now=now,available=self.social_available(),weights=weights)
        if event is None:
            return self.social_is_active()
        if event.kind=="invite":
            return self._social_start_event(event)
        self._social_finish_event(event)
        return self.social_is_active()

    def social_respond(self,choice,token=None):
        invite=self.social_invite()
        if not invite or token not in (None,invite.token):
            return False
        event=self._social.respond(invite.token,choice,self._social_context(explicit_menu=True))
        if event is None:
            return False
        if event.kind=="accepted":
            return self._social_start_event(event)
        self._social_finish_event(event)
        return event.kind in ("later","declined")

    def start_social_play(self,toy):
        if not self._life_social or toy not in self.social_available():
            return False
        # An explicit selection may resolve the matching active offer, never
        # silently restart it or displace a genuine meal/work/nap.
        invite=self.social_invite()
        if invite and invite.toy==toy:
            return self.social_respond("accept",invite.token)
        ctx=self._social_context(explicit_menu=True)
        if ctx.busy not in ("idle","social") or ctx.priority or ctx.quiet:
            if self._life_bubbles and not self._quiet and self.isVisible():
                self._bubble.say("唔，等我忙完这一小会儿吧。")
            return False
        if self.social_is_active():
            self._cancel_social("operation")
        event=self._social.start_play(toy,self._social_context(explicit_menu=True))
        return self._social_start_event(event,manual=True) if event else False

    def stop_social_play(self):
        invite=self.social_invite()
        if invite:
            return self.social_respond("later",invite.token)
        play=self._social.play
        if play is None:
            return False
        old=self._social.cancel("operation")
        if old and self.isVisible() and not self._quiet and self._social_toy==old.toy:
            from dataclasses import replace
            self._social_finish_event(replace(old,kind="later",line="先收好玩具吧。"))
        else:
            self._cancel_social("operation")
        return bool(old)

    def _social_click_toy(self,token):
        # A mouse gesture alone is never a completed round. We call the pure
        # director only after all the corresponding authored frames finish.
        if token!=self._social_token:
            return
        if self._social_stage=="invite_wait":
            self.social_respond("accept",token)
        elif self._social_stage=="play_wait" and self._social.play:
            self._bubble.dismiss()
            self._social_round=self._social.play.completed+1
            self._social_play_clip(_SOCIAL_TOYS[self._social_toy][3],"round")

    def _emit_social_touch(self,action,zone,snapshot):
        event=self._social.decide_touch(zone,snapshot) if snapshot else None
        if event is not None or snapshot is None or not snapshot.enabled:
            self._cancel_visitor()
            if self._social_stage!="emotion":
                self._cancel_social("touch")
            if self._episode_id is None and not self._social_read_resume:
                self._episode_director.suppress()
        self._social_touch_event=(event,snapshot) if snapshot else None
        try:
            self._emit(action)
        finally:
            self._social_touch_event=None
            self._social_read_resume=False

    def _social_touch_react(self,event,ctx,action):
        """Return True when visual response is handled without old duplicate."""
        if ctx is None:
            return False
        if ctx.busy=="eat":
            # Do not disturb/completely replay a real food receipt. A single
            # local speech response may occur while its current clip stays.
            if ctx.enabled:
                self._social_line(event)
            return True
        if not ctx.enabled:
            return False
        if event is None:
            # A rapid repeat was throttled by the director. Preserve an
            # existing animation, journal and inventory, and don't spam bubbles.
            return not ctx.quiet and ctx.visible
        if ctx.quiet:
            return False
        group=None
        if ctx.busy in ("sleep","nap") and self.is_sleeping():
            if event.emotion in ("annoyed","startled","curious"):
                group="social_sleep_disturbed"
            else:
                self._social_line(event)
                return True
        elif ctx.busy=="read" and ctx.stage in ("hold","reply"):
            if ctx.stage=="reply":
                # A second touch during a response can change tone, but
                # cannot enqueue more animation or indefinitely pause a book.
                self._social_line(event)
                return True
            group={"read_glance":"social_read_glance",
                   "read_pleased":"social_read_pleased",
                   "read_page":"read",
                   "read_disturbed":"social_read_disturbed"}.get(event.reaction)
            if group in ("social_read_glance","social_read_pleased","read"):
                seq=list(self._art.seat_clips.get(group,()))
                if seq and self._art.seat_groups.get(self._frame) in ("read","episode_read_hold"):
                    # Softly interrupt the existing held-book frame, then
                    # continue the SAME active episode and remaining frames.
                    # No cancel/restart, no extra journal/real-job receipt.
                    reply_frames=len(seq)
                    if self._clip:
                        saved=self._clip[self._clip_index]
                        remain=self._frame_timer.remainingTime()
                        resume=(saved[0],max(80,remain if remain>=0 else saved[1]),saved[2])
                        seq+= [resume]+list(self._clip[self._clip_index+1:])
                    else:
                        seq+=[(self._frame,250,0.)]
                    self._direct_until=time.monotonic()+1.5
                    self._start_clip(seq,episode_id=self._episode_id)
                    self._read_reply_frames=reply_frames
                # If the proper drawing is absent, use a short contextual
                # line while keeping the actual book, not a random gesture.
                self._social_line(event)
                return True
            if group!="social_read_disturbed":
                self._social_line(event)
                return True
        elif event.emotion in ("annoyed","startled","embarrassed"):
            group="social_guard" if event.zone in ("ears","tail") else "social_refuse"
        elif event.emotion in ("pleased","playful"):
            group="pat" if event.reaction=="pat" else "social_accept"
        frames=list(self._art.seat_clips.get("pat",())) if group=="pat" else self._social_pose(group) if group else []
        if self._episode_id is not None and event.preserve_scene:
            # Only the held-book interruption has a real close/reopen
            # sequence. Other busy scenes receive a local speech response.
            if (group=="social_read_disturbed" and frames and self._episode_id=="read"
                    and self._art.seat_groups.get(self._frame) in ("read","episode_read_hold")
                    and self._social_read_resume):
                self.cancel_episode(resume_read=True)
            else:
                self._social_line(event)
                return True
        if (frames and group=="social_read_disturbed" and self._social_read_resume
                and self._life_activity!="read"):
            # Actually close the interrupted book before the existing semantic
            # fresh reopening. An active paid read job keeps its held pose.
            frames+=list(self._art.seat_clips.get("episode_read_exit",()))
        if not frames:
            if event.preserve_scene:
                self._social_line(event)
                return True
            return False
        self._cancel_social("touch",reset_clip=False)
        self._social_stage="emotion"
        self._leave_after_clip=None
        self._rest="sleep" if ctx.busy in ("sleep","nap") and self.is_sleeping() else "sitting"
        self._glance=None
        self._direct_until=time.monotonic()+1.5
        self._start_clip(frames,social_phase="emotion")
        self._social_line(event)
        return True

    def _flags(self) -> Qt.WindowType:
        flags = _WINDOW.Tool | _WINDOW.FramelessWindowHint | _WINDOW.WindowDoesNotAcceptFocus
        return flags | _WINDOW.WindowStaysOnTopHint if self._top else flags

    def _hover_text(self) -> str:
        """Describe actual domain job or visible animation, not plans/mood guesses."""
        group=self._art.seat_groups.get(self._frame,"")
        if self.is_showing_meal():
            return "正在吃东西"
        if self._life_activity=="nap" or self.is_sleeping():
            return "正在小睡"
        if self._life_activity in ("read","garden","shop"):
            if self._life_activity=="read" and self._hover_point is not None and self._zone(self._hover_point)=="book":
                return "正在读书 · 点书看看"
            return {"read":"正在读书","garden":"正在照料花草","shop":"正在花店帮忙"}[self._life_activity]
        if self._visitor_layer.active():
            return "正在看访客"
        if self._social_stage in ("invite_enter","invite_wait"):
            return "想邀请你玩"
        if self._social_stage in ("manual_enter","play_enter","play_wait","round"):
            return "正在玩毛线球" if self._social_toy=="ball" else "正在玩纸蝴蝶"
        if self._social_stage=="end":
            return "正在收拾玩具"
        if self._wandering:
            look=self._wander_look_range
            return "散步中，停下来看一看" if look and look[0]<=self._clip_index<look[1] else "正在散步"
        if self._episode_id in WEATHER_RENDERERS and self._episode_id in CLIPS:
            return "正在"+CLIPS[self._episode_id].label
        labels={"read":"正在读书","garden":"正在照料花草","play":"正在玩耍",
                "stretch":"正在伸懒腰","groom":"正在整理发卡","tea":"正在喝茶",
                "diary":"正在写日记","yawn":"打了个哈欠","blanket":"抱着小毯子",
                "groom_tail":"正在整理尾巴","fold_paper":"正在折纸","mirror":"正在照镜子",
                "roly_poly":"正在玩不倒翁","observe":"正在安静观察","cushion":"靠着软垫",
                "shift_pose":"正在调整坐姿","read_funny":"正在看书","shopwrap":"正在包花束"}
        if self._episode_id in labels:
            if self._episode_id=="read" and self._hover_point is not None and self._zone(self._hover_point)=="book":
                return "正在读书 · 点书看看"
            return labels[self._episode_id]
        if self._episode_id in CLIPS:
            return "正在"+CLIPS[self._episode_id].label
        if self._clip and group in labels:
            return labels[group]
        if self._life_hungry:
            return "有点饿了"
        mood=self._visible_idle_mood()
        if mood:
            return "心情不错，坐着休息" if mood.kind in ("pleased","playful") else "想自己安静坐一会儿"
        return "坐着休息" if self._rest=="sitting" else "安静待着"

    def _clear_hover(self):
        if not hasattr(self,"_hover_timer"):
            return
        self._hover_timer.stop()
        self._hover_status.hide()
        self._hover_point=None
        self._hover_moved_at=float('-inf')
        self._hover_seen=False

    def _hover_valid(self):
        return bool(self._hover_point is not None and self.isVisible() and
                    self._press is None and not self._dragging and not self._scene_blocked and
                    not self._quick.isVisible() and not self._bubble.isVisible() and
                    self._zone(self._hover_point) not in (None,"social_toy","social_toy_moving"))

    def _hover_update(self):
        # No desktop cursor polling. A retained local event location is
        # rechecked only on a real frame/state transition.
        if not hasattr(self,"_hover_timer") or self._hover_point is None:
            return
        if not self._hover_valid():
            self._clear_hover()
        elif self._hover_status.isVisible():
            self._hover_status.show_status(self._hover_text())

    def _hover_track(self,point):
        first=self._hover_point is None
        if first or self._hover_point != point:
            self._hover_moved_at=time.monotonic()
        self._hover_point=QPointF(point)
        if not self._hover_valid():
            self._clear_hover()
        elif first and not self._hover_seen:
            self._hover_timer.start(650)

    def _hover_timeout(self):
        if self._hover_status.isVisible():
            self._hover_status.hide()
            return
        if self._hover_valid() and not self._hover_seen:
            self._hover_seen=True
            self._hover_status.show_status(self._hover_text())
            self._hover_timer.start(3000)
        else:
            self._clear_hover()

    def apply_settings(self, settings: dict) -> None:
        """Apply size multiplier, quiet state and optional topmost preference."""
        visible, prior = self.isVisible(), self.pos()
        old_size = self.size()
        old_top = self._top
        try:
            scale = float(settings.get("size", self._scale))
        except (ValueError, TypeError):
            scale = 1.0
        if not math.isfinite(scale):
            scale = 1.0
        self._scale = min(2.0, max(0.55, scale))
        self._quiet = bool(settings.get("quiet", self._quiet))
        self._life_social=bool(settings.get("life_social",self._life_social))
        self._life_invites=bool(settings.get("life_invites",self._life_invites))
        if not self._life_invites and self._social.invitation:
            self._cancel_social("disabled")
        if self._quiet or not self._life_social:
            self._cancel_social("quiet" if self._quiet else "disabled")
        self._life_bubbles = bool(settings.get("life_bubbles", self._life_bubbles))
        if not self._life_bubbles or self._quiet:
            self._dismiss_weather_line()
            self._dismiss_scene_line()
        self._life_auto = bool(settings.get("life_auto", self._life_auto))
        old_routine = self._life_routine
        self._life_routine = bool(settings.get("life_routine", self._life_routine))
        old_wander, old_prop = self._life_wander, self._life_desk_prop
        self._life_wander = bool(settings.get("life_wander", self._life_wander))
        if self._life_wander and not old_wander:
            self._defer_wander(time.monotonic(), fresh=True)
        self._life_desk_prop = bool(settings.get("life_desk_prop", self._life_desk_prop))
        if self._prop_use_range is not None and (old_wander!=self._life_wander or old_prop!=self._life_desk_prop):
            self.cancel_episode()
        self._life_frequency = str(settings.get("life_frequency",self._life_frequency))
        if self._life_frequency!=self._social_profile:
            self._social.configure_pacing(self._life_frequency)
            self._social_profile=self._life_frequency
        self._apply_visitor_settings(settings)
        geometry_changed = (round(_SIZE.width() * self._scale) != old_size.width() or
                            old_top != bool(settings.get("always_on_top", self._top)))
        if geometry_changed:
            self._clear_hover()
            self._cancel_social("operation")
        if self._quiet or geometry_changed:
            self._cancel_visitor()
        if self._quiet or not self._life_auto or geometry_changed or old_routine!=self._life_routine:
            self.cancel_episode()
            self._episode_director.suppress()
        group=self._art.seat_groups.get(self._frame,"")
        if self._quiet and (group in ("read","garden","shop") or group.startswith(("episode_shopwrap_","episode_read_funny_"))):
            self._leave_after_clip=None
            self._start_clip([])
        if self._wandering and (self._quiet or not self._life_auto or not self._life_wander or geometry_changed):
            self._stop_wander(return_home=True)
        self._top = bool(settings.get("always_on_top", self._top))
        if old_top != self._top:
            self._bubble.dismiss()
            self._quick.dismiss()
            self.setWindowFlags(self._flags())
        self.setFixedSize(round(_SIZE.width() * self._scale), round(_SIZE.height() * self._scale))
        if getattr(self, "_ready", False):
            # Resize around the user's anchor, never an autonomous stroll.
            if old_size != self.size():
                base = self._home_anchor + QPoint((old_size.width() - self.width()) // 2,
                                                   old_size.height() - self.height())
                new_home = self._bounded(base)
                changed = new_home != self._home_anchor
                self._home_anchor = new_home
                self.move(new_home)
                if changed:
                    self._on_position(new_home.x(), new_home.y())
            else:
                self.move(self._bounded(self.pos()))
            if visible and old_top != self._top:
                self.show()
        self._sync_desk_prop()
        self.update()

    def _get_screen(self, p: QPoint):
        screen = QGuiApplication.screenAt(p)
        if screen is not None:
            return screen
        screens = QGuiApplication.screens()
        if not screens:
            return None
        def dist(s):
            r = s.availableGeometry()
            dx = p.x() - min(max(p.x(), r.left()), r.right())
            dy = p.y() - min(max(p.y(), r.top()), r.bottom())
            return dx * dx + dy * dy
        return min(screens, key=dist)

    def _bounded(self, pos: QPoint, screen=None) -> QPoint:
        if screen is None:
            screen = self._get_screen(pos + QPoint(self.width() // 2, self.height() // 2))
        if screen is None:
            return pos
        r = screen.availableGeometry()
        # Transparent side gutters are useful for taking the actual illustrated
        # paws right up to an edge without hiding the character or its menu.
        overhang = round(25 * self._scale)
        left, right = r.left() - overhang, r.right() - self.width() + overhang + 1
        top, bottom = r.top(), r.bottom() - self.height() + 1
        return QPoint(max(left, min(pos.x(), right)), max(top, min(pos.y(), bottom)))

    def _prop_layout(self):
        """Select one side, never leaving the current screen or wander leash."""
        if not hasattr(self, "_home_anchor"):
            return None
        s=self._scale
        home=self._home_anchor
        screen=self._get_screen(home+QPoint(self.width()//2,self.height()//2))
        if screen is None:
            return None
        region=screen.availableGeometry()
        size=round(57*s)
        center=home.x()+self.width()//2
        floor=home.y()+round(179*s)
        # Prefer the same right-hand desk corner unless there is less space;
        # no random movement of the prop between ticks.
        choices=[]
        for sign in (1,-1):
            distance=round((101 if self._life_wander else 59)*s)
            prop_x=center+sign*distance
            rect=QRect(prop_x-size//2, floor-size+round(1*s),size,size)
            if not region.contains(rect):
                continue
            target=self._bounded(home+QPoint(sign*round(60*s),0),screen)
            walk=abs(target.x()-home.x()) if self._life_wander else 0
            if self._life_wander and walk<round(24*s):
                # A constrained side does not pretend to be a destination.
                continue
            choices.append((walk,rect,target if self._life_wander else None))
        if choices:
            _,rect,target=max(choices,key=lambda c:c[0])
            return rect,target,screen
        # Very narrow/edge placements stay inside the stationary side gutter.
        for sign in (1,-1):
            rect=QRect(center+sign*round(59*s)-size//2, floor-size+round(s),size,size)
            if region.contains(rect):
                return rect,None,screen
        return None

    def _sync_desk_prop(self):
        if not hasattr(self,"_desk_prop"):
            return
        hidden=(not self._life_desk_prop or self._quiet or not self.isVisible() or
                self._scene_blocked or self._dragging or self.social_is_active() or not self._desk_prop.available())
        using=self._prop_use_range
        if using is not None and using[0]<=self._clip_index<using[1]:
            hidden=True
        layout=None if hidden else self._prop_layout()
        if layout is None:
            self._desk_prop.hide()
        else:
            self._desk_prop.arrange(layout[0], self._desk_flower_stage)

    def _prop_scene(self, sequence):
        """Compose real stand/walk/sit and flower art as one bounded episode."""
        if not (self._life_desk_prop and self._desk_flower_stage==3 and
                self._desk_prop.isVisible() and len(sequence)>2):
            return sequence,None,None
        layout=self._prop_layout()
        if layout is None:
            return sequence,None,None
        rect,target,screen=layout
        start=QPoint(self.pos())
        home=self._bounded(self._home_anchor,screen)
        # Hide the independent flower ONLY while the authored action holds it.
        # First/last neutral pauses stay rooted at the corner.
        if target is None or not self._life_wander:
            near=abs(start.x()+self.width()//2-rect.center().x())<=round(82*self._scale)
            return (sequence,None,(1,len(sequence)-1)) if near else (sequence,None,None)
        if abs(target.x()-start.x())<round(24*self._scale):
            return sequence,None,(1,len(sequence)-1)
        if (abs(start.x()-home.x())>round(66*self._scale) or start.y()!=home.y()):
            return sequence,None,None
        art=self._art.seat_clips
        stand=list(art.get("episode_stand",()))
        sit=list(art.get("episode_sit",()))
        out=list(art.get("episode_walk_right" if target.x()>start.x() else "episode_walk_left",()))
        back=list(art.get("episode_walk_right" if home.x()>target.x() else "episode_walk_left",()))
        if not (stand and sit and len(out)>=4 and len(back)>=4):
            return sequence,None,None
        def walking(frames,a,b):
            return [a+QPoint(round((b.x()-a.x())*(i+1)/len(frames)),0) for i in range(len(frames))]
        # The held flower disappears only after arrival. It reappears before
        # leaving. No other clip/timer competes with this route.
        arrive=stand+out+sit
        leave=stand+back+sit
        positions=([start]*len(stand)+walking(out,start,target)+[target]*len(sit)+
                   [target]*len(sequence)+[target]*len(stand)+walking(back,target,home)+[home]*len(sit))
        return arrive+sequence+leave,positions,(len(arrive)+1,len(arrive)+len(sequence)-1)

    def reset_position(self) -> None:
        self._cancel_social("operation")
        self.cancel_episode()
        self._cancel_visitor()
        self._stop_wander()
        self._episode_director.suppress()
        self._reset(notify=True)

    def _reset(self, notify: bool) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            r = screen.availableGeometry()
            self.move(self._bounded(QPoint(r.right() - self.width() - 26,
                                            r.bottom() - self.height() + 1), screen))
        self._home_anchor = QPoint(self.pos())
        self._sync_desk_prop()
        if notify:
            self._on_position(self.x(), self.y())

    def _screen_added(self, screen) -> None:
        screen.availableGeometryChanged.connect(self._layout_changed)
        self._layout_changed()

    def _layout_changed(self, *args) -> None:
        self._cancel_social("operation")
        self._cancel_visitor()
        self.cancel_episode()
        self._episode_director.suppress()
        self._stop_wander()
        self._home_anchor = self._bounded(self._home_anchor)
        self.move(self._home_anchor)
        self._sync_desk_prop()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._user_activity = time.monotonic()
        self._defer_wander(self._user_activity, fresh=True)
        self._idle_timer.start(3600)
        self._sync_desk_prop()

    def hideEvent(self, event) -> None:
        self._clear_hover()
        self._cancel_social("hidden",reset_clip=False)
        self._social_touch_capture=None
        self._social_read_resume=False
        self._idle_timer.stop()
        self._frame_timer.stop()
        self._spark_timer.stop()
        self._hold_timer.stop()
        self._cancel_visitor()
        self._ambient_timer.stop()
        self._ambient_pending = None
        self._ambient_events.clear()
        self.cancel_episode()
        self._episode_director.suppress()
        self._stop_wander(return_home=True)
        if hasattr(self, "_home_anchor"):
            self.move(self._bounded(self._home_anchor))
        self._bubble.dismiss()
        self._quick.dismiss()
        self._press = None
        self._dragging = False
        self._clip = []
        self._clip_presentation = None
        self._offset = 0.0
        self._return_to_rest()
        self._desk_prop.hide()
        super().hideEvent(event)

    def moveEvent(self, event) -> None:
        self._clear_hover()
        if hasattr(self,"_visitor_layer"):
            self._cancel_visitor()
        if hasattr(self, "_bubble") and self._bubble.isVisible():
            self._bubble.place()
        if hasattr(self, "_quick") and self._quick.isVisible():
            self._quick.place()
        super().moveEvent(event)

    def _target(self) -> QRectF:
        if self._frame in self._art.seat_layout:
            anchor=self._art.seat_layout[self._frame]
            pic=self._art.pixmaps[self._frame]
            # Use the first pose's shared baseline and visible height for
            # every frame. Individual alpha bounding boxes are never used
            # to recenter or resize during action playback.
            k=145*self._scale/max(1,anchor.height())
            ax=anchor.x()+anchor.width()/2.
            return QRectF(self.width()/2.-ax*k,179*self._scale-(anchor.bottom()+1)*k,
                          pic.width()*k,pic.height()*k)
        if self._frame[0] == -1:
            pic = self._art.pixmaps.get(self._frame)
            if pic and pic.height() > 0:
                h = 145 * self._scale
                w = pic.width() / pic.height() * h
                return QRectF((self.width() - w) * 0.5, 179 * self._scale - h, w, h)
        return QRectF((self.width() - 161 * self._scale) * 0.5 + self._offset * self._scale,
                      10.5 * self._scale, 161 * self._scale, 174.42 * self._scale)

    def _emit(self, action: str, *, ambient: bool = False) -> None:
        old, old_action = self._ambient_callback, self._active_action
        self._ambient_callback, self._active_action = ambient, action
        try:
            self._on_action(action)
        finally:
            self._ambient_callback, self._active_action = old, old_action

    def show_quick_actions(self) -> None:
        """Explicit quick-action palette; callable from a tray/menu too."""
        self._clear_hover()
        self._cancel_social("panel")
        self._social_touch_capture=None
        self._social_read_resume=False
        self._cancel_visitor()
        self.cancel_episode()
        self._stop_wander()
        self._episode_director.cancel()
        self._episode_director.suppress()
        self._bubble.dismiss()
        self._quick.open()

    def _held(self) -> None:
        if self._press is not None and not self._dragging:
            self._hold_triggered = True
            self.show_quick_actions()

    def update_life(self, life: dict, settings: dict | None = None) -> None:
        """Mirror the life controller visually; never change inventory or saves."""
        if settings is not None:
            self._life_social=bool(settings.get("life_social",self._life_social))
            self._life_invites=bool(settings.get("life_invites",self._life_invites))
            if not self._life_invites and self._social.invitation:
                self._cancel_social("disabled")
            if not self._life_social:
                self._cancel_social("disabled")
            self._life_bubbles = bool(settings.get("life_bubbles", self._life_bubbles))
            if not self._life_bubbles or self._quiet:
                self._dismiss_scene_line()
            self._life_auto = bool(settings.get("life_auto", self._life_auto))
            routine = bool(settings.get("life_routine", self._life_routine))
            if routine != self._life_routine:
                self.cancel_episode()
                self._episode_director.suppress()
            self._life_routine = routine
            old_wander=self._life_wander
            self._life_wander = bool(settings.get("life_wander", self._life_wander))
            if self._life_wander and not old_wander:
                self._defer_wander(time.monotonic(),fresh=True)
            self._life_frequency = str(settings.get("life_frequency",self._life_frequency))
            if self._life_frequency!=self._social_profile:
                self._social.configure_pacing(self._life_frequency)
                self._social_profile=self._life_frequency
            self._apply_visitor_settings(settings)
        self._life_has_food=any(life.get("foods",{}).values())
        self._quick.refresh_food()
        act=life.get("activity")
        activity=act.get("id") if isinstance(act,dict) else None
        wearable=life.get("equipped")
        hungry=life_is_hungry(life.get("fullness"))
        if (activity,wearable,hungry)!=(self._life_activity,self._life_wearable,self._life_hungry):
            old_activity=self._life_activity
            changed_activity=activity!=old_activity
            self._life_activity,self._life_wearable,self._life_hungry=activity,wearable,hungry
            if changed_activity or hungry:
                self._cancel_social("receipt" if hungry else "operation")
                self.cancel_episode()
            if changed_activity and old_activity == "nap" and self.is_sleeping():
                # A real arranged nap ends when its domain timer settles,
                # even if a panel delays the optional happy/wake animation.
                self._rest = "sitting"
                self._nap_until = 0.
                self._schedule_awake(time.monotonic())
            if changed_activity:
                self._last_shopwrap=False
                self._last_read_funny=False
                self._next_activity_motion=time.monotonic()+self._activity_gap() if activity in ("read","garden","shop") else float("inf")
                group=self._art.seat_groups.get(self._frame,"")
                if (group==old_activity and old_activity in ("read","garden","shop") or
                        old_activity=="shop" and group.startswith("episode_shopwrap_") or
                        old_activity=="read" and group.startswith(("episode_read_funny_","social_read_"))):
                    self._leave_after_clip=None
                    self._start_clip([])
            if not self._clip and not self._press and not self._dragging:
                if changed_activity and activity in ("read","garden","shop"):
                    self._rest="sitting"
                    self._glance=None
                self._return_to_rest()
            else:
                self.update()
        if self._wandering and (not self._life_wander or not self._life_auto or activity or hungry):
            self._stop_wander(return_home=True)
        self._hover_update()
        if not self._life_auto:
            self.cancel_episode()
            self._episode_director.suppress()
        if not self._visitor_allowed():
            self._cancel_visitor()

    set_life_state = update_life

    def _visitor_gap(self) -> float:
        bounds=(480,900) if self._life_frequency=="lively" else (1050,1800) if self._life_frequency=="quiet" else (720,1500)
        return random.uniform(*bounds)

    def _apply_visitor_settings(self,settings:dict) -> None:
        enabled=bool(settings.get("life_visitors",self._life_visitors))
        pref=settings.get("life_preference",self._life_preference)
        pref = pref if pref in ("natural","read","garden","nap") else "natural"
        changed_pref = pref != self._life_preference
        self._life_preference = pref
        if changed_pref and not self.is_sleeping():
            self._nap_not_before = self._nap_rhythm.next_awake_check(pref)
        if enabled!=self._life_visitors:
            self._life_visitors=enabled
            self._cancel_visitor()
            self._priority_visitor=None
            self._visitor_due=time.monotonic()+self._visitor_gap() if self._visitor_eligible else float("inf")
        if not enabled or self._quiet:
            self._cancel_visitor()

    def update_ecology(self, eligible_ids:list[str], context:dict|None=None) -> None:
        """Receive eligible/discovered sprite IDs only; never change ecology."""
        context=context or {}
        self.update_weather_tags(context.get("weather_tags",()))
        stage=context.get("desk_sunflower_stage",0)
        stage=stage if type(stage) is int and 0<=stage<=3 else 0
        if self._desk_flower_stage==3 and stage!=3 and self._prop_use_range is not None:
            self.cancel_episode()
        self._desk_flower_stage=stage
        self._sync_desk_prop()
        known=set(self._art.ecology_visitors)
        def ids(values):
            if not isinstance(values,(list,tuple,set)):
                return set()
            return {x for x in values if isinstance(x,str) and x in known}
        raw=ids(context.get("visitors",eligible_ids))
        historical=ids(context.get("discovered_ids",())) | raw
        allowed=ids(eligible_ids)
        eligible=tuple(sorted(allowed))
        now=time.monotonic()
        if not self._visitor_initialized:
            self._visitor_initialized=True
            self._visitor_known.update(historical)
            if eligible:
                self._visitor_due=now+self._visitor_gap()
        else:
            new=(historical | ids(context.get("newly_discovered",()))) - self._visitor_known
            self._visitor_known.update(historical | new)
            fresh=sorted(new & raw)
            if fresh:
                self._priority_visitor=random.choice(fresh)
                self._visitor_due=min(self._visitor_due,now+random.uniform(90,180))
            elif eligible and not math.isfinite(self._visitor_due):
                self._visitor_due=now+self._visitor_gap()
        self._visitor_eligible=eligible
        if self._visitor_layer.active() and not self._visitor_allowed():
            self._cancel_visitor()

    def _dismiss_weather_line(self):
        if hasattr(self,"_bubble") and self._weather_line_text and self._bubble._text==self._weather_line_text:
            self._bubble.dismiss()
        self._weather_line_pending=None
        self._weather_line_spec=None
        self._weather_line_text=""

    def update_weather_tags(self, tags):
        from daily_life import normalize_weather, CLIPS
        normalized=normalize_weather(tags)
        self._weather_tags=normalized
        spec=self._weather_line_spec
        if spec is not None and not spec.weather.intersection(normalized):
            self._dismiss_weather_line()
        active=CLIPS.get(self._episode_id)
        if active is not None and active.weather and not active.weather.intersection(normalized):
            self.cancel_episode()
            self._episode_director.suppress()

    def _maybe_weather_line(self):
        # Talk only on the concluding neutral pause, not over the detailed
        # umbrella/lamp/gesture. No separate behavior or timer is started.
        spec=self._weather_line_pending
        self._weather_line_pending=None
        if not (spec and self._daily is not None and self.isVisible() and self._life_bubbles
                and not self._quiet and not self._scene_blocked and not self._bubble.isVisible()
                and spec.weather.intersection(self._weather_tags)):
            return
        line_fn=getattr(self._daily,"weather_line",None)
        text=line_fn(spec,self._weather_tags) if line_fn else ""
        if text:
            self._weather_line_spec=spec
            self._weather_line_text=text
            self._bubble.say(text)

    def _visitor_allowed(self) -> bool:
        if not (self._life_visitors and self.isVisible() and
                not self._quiet and not self.social_is_active() and self._episode_id is None and
                not self._life_activity and not self._life_hungry and
                not self.is_sleeping() and not self._dragging and self._press is None and
                not self._clip and not self._wandering and not self._bubble.isVisible() and
                not self._quick.isVisible() and self._ambient_pending is None and
                not self._ambient_events and not self._scene_blocked and
                self._visitor_eligible and time.monotonic()>=self._direct_until):
            return False
        if self._visitor_layer.species and self._visitor_layer.species not in self._visitor_eligible:
            return False
        return True

    def is_visitor_active(self) -> bool:
        """Whether a noninteractive desk visitor is currently visible."""
        return self._visitor_layer.active()

    def _visit_pose(self, side: int, elapsed: float, duration: float) -> None:
        """Face, greet, watch, then see the guest off using registered drawings."""
        if (not self.isVisible() or self.social_is_active() or self._clip or
                self._dragging or self._press is not None):
            return
        phase = visitor_phase(elapsed, duration)
        frames = self._art.seat_clips.get("episode_visitor_left" if side < 0 else "episode_visitor_right", ())
        if frames:
            key = frames[min(phase, len(frames)-1)][0]
        else:
            # Old packs still show a quiet seated observation and greeting.
            key = _SEATED["wave"] if phase == 2 else _SEATED["curious"]
        if key not in self._art.images:
            return
        self._rest = "sitting"
        self._glance = None
        self._offset = 0.
        if self._visitor_pose_phase != phase or self._frame != key:
            self._visitor_pose_phase = phase
            self._frame = key
            self._hover_update()
            self.update()

    def _end_visit_pose(self, *, finished=False, species="") -> None:
        if self._visitor_pose_phase is None:
            return
        self._visitor_pose_phase = None
        if not self._clip and not self._dragging and self._press is None:
            self._return_to_rest()
        if finished:
            if species:
                receipt=f"visit:{species}:{uuid4().hex}"
                if self._daily is not None and self._life_routine:
                    self._daily.record_fact("visitor",species,event_id=receipt)
                if self._on_journal:
                    self._on_journal("visitor",species,receipt)
            now = time.monotonic()
            self._settling_until = max(self._settling_until, now + 10.)
            self._defer_wander(now,minimum=30.)
            self._nap_not_before = max(self._nap_not_before, now + 10.)
            self._episode_director.defer_until(now + 10.)

    def _cancel_visitor(self) -> None:
        if hasattr(self,"_visitor_layer") and self._visitor_layer.species:
            self._visitor_layer.dismiss()

    def _maybe_visitor(self, now: float, elapsed: float) -> bool:
        # Long idleness is desirable, not a veto: ambient wakeups do not
        # reset the last deliberate user interaction. A due visitor may arrive
        # in an awake, conflict-free gap even if the user is away for hours.
        if now<self._visitor_due or now<self._settling_until or elapsed<8 or not self._visitor_allowed():
            return False
        priority=self._priority_visitor
        species=priority if priority in self._visitor_eligible else random.choice(self._visitor_eligible)
        self._priority_visitor=None
        self._visitor_due=now+self._visitor_gap()
        self._visitor_layer.arrive(species,random.uniform(8,14))
        return True

    def _activity_gap(self) -> float:
        bounds=(8,18) if self._life_frequency=="lively" else (23,38) if self._life_frequency=="quiet" else (12,25)
        return random.uniform(*bounds)

    def set_scene_blocked(self, blocked: bool, *, preserve_invite=False) -> None:
        """Only the explicit pet menu can answer the shown invitation."""
        blocked = bool(blocked)
        if blocked:
            self._clear_hover()
        preserve=bool(blocked and preserve_invite and self.social_menu_session())
        previously_menu=self._social_menu_open
        self._social_menu_open=preserve
        if blocked and not preserve:
            self._cancel_social("panel")
        elif previously_menu and not blocked and self.social_menu_session():
            # The menu closed without a response selection. Allow a queued
            # explicit QAction first; otherwise cancel neutrally.
            token=self.social_menu_session().token
            QTimer.singleShot(180,lambda: self._cancel_menu_invite(token))
        if self._scene_blocked == blocked:
            return
        self._scene_blocked = blocked
        if blocked:
            self.cancel_episode()
            self._cancel_visitor()
            self._stop_wander(return_home=True)
            self._episode_director.suppress()
        elif self._ambient_events or self._ambient_pending is not None:
            self._ambient_timer.start(100)
        self._sync_desk_prop()

    def _cancel_menu_invite(self,token):
        session=self.social_menu_session()
        if session and session.token==token and not self._social_menu_open:
            self._cancel_social("neutral")

    def can_self_care(self) -> bool:
        """Only an actually free, awake desktop can make a new economy choice."""
        now=time.monotonic()
        return bool(self.isVisible() and self._life_auto and not self._quiet and not self._scene_blocked
                    and not self.social_is_active() and not self._life_activity and not self.is_sleeping()
                    and not self._clip and self._episode_id is None and not self._wandering
                    and not self._dragging and self._press is None and not self._visitor_layer.active()
                    and (self._hover_point is None or (not self._hover_status.isVisible()
                         and now-self._hover_moved_at>=3.))
                    and not self._bubble.isVisible() and not self._quick.isVisible()
                    and self._ambient_pending is None and not self._ambient_events
                    and now>=self._direct_until and now>=self._settling_until
                    and now-self._user_activity>=6.)

    def can_idle_comment(self) -> bool:
        now = time.monotonic()
        return bool(self.isVisible() and self._life_auto and not self._quiet and not self._scene_blocked
                    and not self.social_is_active() and not self._life_activity and not self._life_hungry and not self.is_sleeping()
                    and not self._clip and not self._wandering and not self._dragging and self._press is None
                    and not self._visitor_layer.active() and not self._bubble.isVisible()
                    and not self._quick.isVisible() and self._ambient_pending is None
                    and not self._ambient_events and now >= self._direct_until
                    and now >= self._settling_until and now - self._user_activity >= 6.)

    def consider_episode(self, context: dict, result: dict | None = None) -> bool:
        """Render one persistent visual vignette; never mutate life state."""
        now = time.monotonic()
        self.update_weather_tags(context.get("weather_tags",()))
        allowed = self.isVisible() and self._life_auto and not self._quiet and not self._scene_blocked
        possible = (allowed and not self.social_is_active() and not self._life_activity and not self._life_hungry
                    and not self.is_sleeping() and not self._dragging and self._press is None
                    and not self._clip and not self._wandering and not self._visitor_layer.active()
                    and not self._bubble.isVisible() and not self._quick.isVisible()
                    and self._ambient_pending is None and not self._ambient_events
                    and now >= self._direct_until and now >= self._settling_until
                    and now - self._user_activity >= 6.)
        offered = result is not None and result.get("event") == "ambient"
        hint = str(result.get("animation", "")) if offered else ""
        art = self._art.seat_clips
        available = tuple(k for k in available_episodes(art,v4=self._life_routine and self._daily is not None)
                          if k in SPECS or k in WEATHER_RENDERERS or self._valid_triphase(k))
        if offered and result.get("weather_transition"):
            available=(hint,) if hint in available and hint in WEATHER_RENDERERS else ()
        plan = self._episode_director.offer(
            eligible=possible, enabled=allowed, available=available,
            preference=self._life_preference, hint=hint, opportunity=offered,
            named_flowers=bool(context.get("named_flowers")), now=now,
            facts=context.get("facts",()), weather=context.get("weather_tags",()),
            daily_enabled=self._life_routine)
        if plan is None:
            return False
        neutral = art.get("idle", [((-1, 0), 300, 0.)])[0][0]
        if neutral not in self._art.images:
            neutral = self._art.home
        sequence = compose_episode(plan, art, neutral)
        if not sequence or any(f not in self._art.images for f, _, _ in sequence):
            self._episode_director.discard()
            return False
        self._rest = "sitting"
        self._glance = None
        self._leave_after_clip = "sitting"
        if not self._episode_director.started(plan, now=now):
            self._leave_after_clip = None
            return False
        positions=prop_use=None
        if plan.name=="garden":
            sequence,positions,prop_use=self._prop_scene(sequence)
        self._start_clip(sequence, episode_id=plan.name, positions=positions, prop_use=prop_use)
        self._episode_journal_id=f"episode:{plan.name}:{uuid4().hex}"
        self._weather_line_pending=plan.spec if plan.name in WEATHER_RENDERERS else None
        self._nap_not_before = max(self._nap_not_before,
                                   now + sum(d for _, d, _ in sequence) / 1000 + 15.)
        return True

    def _valid_triphase(self,name: str) -> bool:
        phases=triphase(self._art.seat_clips,name)
        if not phases:
            return False
        sizes=[self._art.images[key].size() for phase in phases for key,_,_ in phase]
        return bool(sizes and all(size==sizes[0] for size in sizes))

    def cancel_episode(self, *, resume_read: bool = False, return_home: bool = True) -> None:
        if self._episode_id is None:
            return
        if self._episode_id in WEATHER_RENDERERS:
            self._dismiss_weather_line()
        self._dismiss_scene_line()
        was_route=self._scene_positions is not None
        reading = self._episode_id == "read" and self._art.seat_groups.get(self._frame) in ("read","episode_read_hold")
        self._episode_director.cancel(allow_read_resume=bool(resume_read and reading))
        self._episode_id = None
        self._leave_after_clip = None
        self._rest = "sitting"
        self._glance = None
        self._start_clip([])
        if was_route and return_home:
            self.move(self._bounded(self._home_anchor))

    def ambient_react(self, animation: str = "idle", text: str = "", *, meaningful: bool = False,
                      receipt: dict | None = None) -> None:
        """True life events outrank purely visual vignettes, never repeat rewards."""
        if not self.isVisible():
            return
        if not meaningful and (not self._life_auto or self._quiet or self._life_activity or
                self._life_hungry or self.is_sleeping() or self.social_is_active() or
                self._episode_id is not None or self._visitor_layer.active() or self._wandering):
            return
        meta = dict(receipt or {})
        receipt_id=meta.get("receipt_id")
        if meaningful and isinstance(receipt_id,str):
            if receipt_id in self._seen_visual_receipts:
                return
            self._seen_visual_receipts=(self._seen_visual_receipts+[receipt_id])[-32:]
        self._cancel_visitor()
        now = time.monotonic()
        if meaningful:
            self._dismiss_scene_line()
            self._cancel_social("receipt")
            self.cancel_episode(resume_read=meta.get("event")=="auto_eat")
            # Bounded visual receipts cross no real resource boundary.
            self._ambient_events = self._ambient_events[-3:] + [(str(animation), str(text), now + 45.,meta)]
            self._ambient_pending = None
        elif not self._ambient_events:
            self._ambient_pending = (str(animation), str(text), now + 7.5)
        self._try_ambient()

    def _try_ambient(self) -> None:
        if not self.isVisible():
            return
        now = time.monotonic()
        self._ambient_events = [v for v in self._ambient_events if v[2] >= now]
        if self._ambient_pending is not None and self._ambient_pending[2] < now:
            self._ambient_pending = None
        queued = bool(self._ambient_events)
        pending = self._ambient_events[0] if queued else self._ambient_pending
        if pending is None:
            return
        if not queued and (not self._life_auto or self._quiet or self._life_activity or
                self._life_hungry or self.is_sleeping() or self.social_is_active() or
                self._episode_id is not None or self._visitor_layer.active() or self._wandering or
                now<self._settling_until or self._scene_blocked):
            self._ambient_pending=None
            return
        animation, text, _ = pending[:3]
        metadata = pending[3] if len(pending)>3 else {}
        if (self._press is not None or self._dragging or self._quick.isVisible()
                or self._scene_blocked or self._bubble.isVisible() or now < self._direct_until
                or (self._clip and self._episode_id is None and not self._wandering)):
            self._ambient_timer.start(600)
            return
        if queued:
            self._ambient_events.pop(0)
            self._ambient_pending = None
        else:
            self._ambient_pending = None
        if self._ambient_events:
            self._ambient_timer.start(800)
        self.cancel_episode()
        self._stop_wander(return_home=True)
        self._leave_after_clip=None
        raw=animation.strip().lower()
        name=_ALIASES.get(raw,raw)
        if queued and name=="feed" and self._life_activity=="nap":
            return
        was_sleeping=self.is_sleeping()
        if was_sleeping and name != "sleep" and self._life_activity != "nap":
            self._schedule_awake(now)
        # Preference ambience is selected by the existing life clock.
        # These borrowed gestures never create an activity or award anything.
        if not self._life_activity and raw in ("read","garden"):
            self._rest="sitting";self._glance=None;self._nap_not_before=max(self._nap_not_before,now+26)
            clip=self._art.seat_clips.get(raw)
            if clip and not self._quiet:
                self._start_clip(list(clip)+[(clip[0][0],1600,0.)])
            elif clip:
                self._start_clip([(clip[0][0],1800,0.)])
            else:
                pose=_LIFE_POSES.get(raw)
                if pose in self._art.images:
                    self._start_clip([(pose,1700,0.)])
                else:
                    self._start_clip([])
            if text and self._life_bubbles and not self._quiet:
                self._bubble.say(text)
            return
        if name=="sleep" or self._life_activity=="nap":
            new_nap=self._begin_nap(now)
            self._show_nap_entry(new_nap)
        else:
            self._rest="sitting"
            self._glance=None
            self._nap_not_before=max(self._nap_not_before,now+26)
            seated=_SEATED.get(name)
            life_pose=_LIFE_POSES.get(self._life_activity)
            gesture=("eat" if name=="feed" else "wake" if was_sleeping else
                     "ear" if name=="curious" and not self._life_activity else
                     "pat" if name=="pleased" and not self._life_activity else None)
            sequence=self._food_sequence(metadata.get("food_id")) if gesture=="eat" else self._art.seat_clips.get(gesture)
            if gesture=="wake":
                sequence=self._nap_exit() or sequence
            elif was_sleeping and gesture=="eat":
                sequence=self._nap_exit()+list(sequence or ())
            presentation="meal" if gesture=="eat" and self._is_meal_receipt(metadata) else None
            if sequence:
                self._start_clip(sequence,presentation=presentation)
            elif name=="feed" and seated in self._art.images:
                self._start_clip([(seated,1250 if not self._quiet else 850,0.0)],presentation=presentation)
            elif life_pose in self._art.images:
                self._start_clip([])
            elif name in ("wave","jump") and not self._quiet and self._art.clips.get(name):
                self._start_clip(self._art.clips[name])
            elif seated in self._art.images and not self._quiet:
                self._start_clip([(seated,1250,0.0)])
            else:
                self._start_clip([])
        if text and self._life_bubbles and not self._quiet:
            self._bubble.say(text)

    def _meal_end(self, sequence, food_id):
        """A real settled meal near a personal lunch/dinner anchor gets rest.

        This merely extends the last non-consuming pose; it never replays the
        eating phase, creates a receipt, feeds on a clock, or earns currency.
        """
        frames=list(sequence or ())
        meal_window=getattr(self._daily,"meal_window",None)
        if (frames and self._life_routine and meal_window and food_id in ("cookie","seed","cake")
                and not self._quiet):
            meal=meal_window()
            if meal in ("lunch","dinner"):
                # New triphasic food sequences finish hands-at-rest naturally.
                # The old fallback food strip may still be holding a cookie,
                # so use the actual neutral pose instead of stretching a bite.
                last=frames[-1][0]
                group=self._art.seat_groups.get(last,"")
                neutral=self._art.seat_clips.get("idle",())
                hold=last if group.endswith("_exit") or not neutral else neutral[0][0]
                duration=1700 if meal=="lunch" else 2200
                frames.append((hold,duration,0.))
                self._settling_until=max(self._settling_until,time.monotonic()+sum(d for _,d,_ in frames)/1000.+12.)
        return frames

    def _food_sequence(self, food_id) -> list:
        art=self._art.seat_clips
        if food_id=="cookie":
            seq=compose_snack(art)
            if seq:
                sizes=[self._art.images[k].size() for k,_,_ in seq]
                if sizes and all(z==sizes[0] for z in sizes):
                    return self._meal_end(seq,food_id)
            return self._meal_end(art.get("eat", ()),food_id)
        if food_id in ("seed","cake"):
            name="eat_"+food_id
            if self._valid_triphase(name):
                phases=triphase(art,name)
                return self._meal_end([f for phase in phases for f in phase],food_id)
            # Without the complete authored pack, a satisfied face is truthful;
            # never show the sunflower cookie as the wrong food.
            pose=_SEATED["pleased"]
            if pose in self._art.images:
                return self._meal_end([(pose,1200,0.)],food_id)
            return self._meal_end(art.get("idle", ()),food_id)
        return list(art.get("eat", ()))  # prior callers without food metadata

    def _nap_phases(self):
        return triphase(self._art.seat_clips,"nap") if self._valid_triphase("nap") else None

    def _nap_exit(self) -> list:
        phases=self._nap_phases()
        return list(phases[2]) if phases and not self._quiet else []

    def _show_nap_entry(self, first: bool) -> None:
        phases=self._nap_phases()
        if first and phases and not self._quiet:
            self._start_clip(phases[0])
        else:
            self._start_clip([])

    def _defer_wander(self, now, *, fresh=False, minimum=None):
        # Independent of frequent idle/blink ticks. A direct interaction or
        # scene completion must never shorten an already scheduled quiet gap.
        bounds=(240,420) if self._life_frequency=="lively" else (720,1200) if self._life_frequency=="quiet" else (360,720)
        due=now+(random.uniform(*bounds) if minimum is None else minimum)
        self._next_caper=due if fresh else max(self._next_caper,due)

    def _wander_eligible(self,now):
        return bool(self._life_wander and self.can_idle_comment() and
                    self._episode_id is None and self._episode_director._active_plan is None and
                    self._glance is None and self._hover_point is None and
                    now-self._user_activity>=45. and now>=self._next_caper and
                    not (self._life_routine and self._daily is not None and self._daily.should_rest()))

    def _start_wander(self) -> bool:
        """One opt-in walk with real travel, two observation stops, and rest."""
        now=time.monotonic()
        if not self._wander_eligible(now):
            return False
        screen = self._get_screen(self._home_anchor + QPoint(self.width()//2, self.height()//2))
        if screen is None:
            return False
        home = self._bounded(self._home_anchor, screen)
        start = self.pos()
        distance = round(random.uniform(35, 66) * self._scale)
        for sign in random.sample((-1, 1), 2):
            target = self._bounded(home + QPoint(sign*distance, 0), screen)
            if (abs(target.x()-start.x()) < round(24*self._scale) or
                    abs(target.x()-home.x()) < round(24*self._scale)):
                continue
            facing = 1 if target.x() > start.x() else -1
            return_facing = 1 if home.x() > target.x() else -1
            poses = self._art.seat_clips
            left = poses.get("episode_walk_left", ())
            right = poses.get("episode_walk_right", ())
            # Missing authored walking or seated transitions are never a
            # reason to use the legacy, fast running atlas.
            stand,sit=poses.get("episode_stand",()),poses.get("episode_sit",())
            strips=(left,right,stand,sit)
            if not all(len(strip)>=4 for strip in strips):
                return False
            sizes={(self._art.images[f].width(),self._art.images[f].height()) for strip in strips for f,_,_ in strip}
            if len(sizes)!=1 or next(iter(sizes)) not in ((480,540),(480,640)):
                return False
            out=right if facing>0 else left
            back=right if return_facing>0 else left
            enter=stand if self._rest=="sitting" else ()
            leave=sit
            self._defer_wander(now)
            self._wander_start, self._wander_target = QPoint(start), target
            self._wander_home, self._wander_screen = home, screen
            self._wander_enter_len = len(enter)
            sequence=[]; positions=[]
            def stationary(frames,where):
                sequence.extend(frames)
                positions.extend([QPoint(where)]*len(frames))
            def walking(frames,a,b):
                sequence.extend(frames)
                positions.extend(a+QPoint(round((b.x()-a.x())*(i+1)/len(frames)),0)
                                 for i in range(len(frames)))
            def observe(side,where,wait):
                name="episode_walk_observe_"+("right" if side>0 else "left")
                look=list(poses.get(name,()))
                if (len(look)<4 or any((self._art.images[f].width(),self._art.images[f].height())
                                      !=next(iter(sizes)) for f,_,_ in look)):
                    # A genuine stationary standing pose remains usable if a
                    # lookout drawing is absent. Never freeze a running frame.
                    look=[stand[-1]]
                pivot=min(2,len(look)-1)
                stationary(look[:pivot+1],where)
                stationary([(look[pivot][0],wait,0.)],where)
                stationary(look[pivot+1:],where)
            stationary(enter,start)
            out_steps=list(out)*4
            self._wander_out_len=len(out_steps)
            walking(out_steps,start,target)
            look_start=len(sequence)
            observe(facing,target,random.randint(7400,9000))
            self._wander_look_range=(look_start,len(sequence))
            middle=target+QPoint(round((home.x()-target.x())*.53),0)
            back_steps=list(back)*2
            self._wander_back_len=2*len(back_steps)
            walking(back_steps,target,middle)
            observe(return_facing,middle,random.randint(4800,6700))
            walking(back_steps,middle,home)
            stationary(leave,home)
            self._wander_spoke=False
            self._wandering = True
            self._rest = "standing"
            self._leave_after_clip = "sitting"
            self._start_clip(sequence,positions=positions)
            # Even if the app dispatches an idle step mid-walk, it will not
            # start a second scene. Preserve the original start-based gap.
            return True
        return False

    def _stop_wander(self, rest=True, *, return_home=False) -> None:
        if not self._wandering:
            return
        self._wandering = False
        self._dismiss_scene_line()
        self._wander_look_range=None
        self._frame_timer.stop()
        self._clip = []
        self._clip_presentation = None
        self._scene_positions=None
        self._prop_use_range=None
        self._offset = 0.0
        if return_home:
            self.move(self._bounded(self._home_anchor))
        if rest:
            self._rest = "sitting"
            self._leave_after_clip = None
            self._return_to_rest()
        # An interrupted stroll may be transiently off the anchor. Only a
        # user's drag/reset writes coordinates. Future strolls stay leashed.

    def _return_to_rest(self) -> None:
        self._offset = 0.0
        if self._rest == "sleep":
            phases=self._nap_phases()
            wake=self._art.seat_clips.get("wake")
            self._frame = phases[1][0][0] if phases else wake[0][0] if wake else next((key for key in (_SEATED["sleep"], (8, 3), self._art.home)
                                if key in self._art.images), self._art.home)
        elif self._rest == "sitting" and (-1, 0) in self._art.images:
            activity=self._life_activity or ("hungry" if self._life_hungry else None)
            pose=_LIFE_POSES.get(activity)
            motion=self._art.seat_clips.get(activity)
            neutral=self._art.seat_clips.get("idle")
            mood=self._visible_idle_mood()
            mood_art=()
            if mood:
                if mood.kind in ("pleased","playful"):
                    mood_art=self._art.seat_clips.get("social_idle_pleased") or self._art.seat_clips.get("pat",())
                else:
                    mood_art=self._art.seat_clips.get("social_idle_annoyed") or self._art.seat_clips.get("social_guard",())
            if motion:
                self._frame=motion[0][0]
            elif mood_art:
                self._frame=mood_art[min(2,len(mood_art)-1)][0]
            else:
                self._frame=pose if pose in self._art.images else neutral[0][0] if neutral else (-1,0)
        elif self._glance in self._art.images:
            self._frame = self._glance
        else:
            self._frame = self._art.home
        self._hover_update()
        self.update()

    def _start_clip(self, sequence, repeat: bool = False, *, episode_id: str | None = None,
                    positions=None, prop_use=None, social_phase=None, presentation=None) -> None:
        if social_phase is None and self.social_is_active():
            self._cancel_social("operation",reset_clip=False)
        self._social_clip_phase=social_phase
        self._read_reply_frames=0
        if episode_id!=self._episode_id:
            self._episode_scene_spoke=False
            self._dismiss_scene_line()
        if self._episode_id is not None and episode_id != self._episode_id:
            self._episode_director.cancel()
            self._episode_journal_id=None
        if episode_id is None:
            self._episode_journal_id=None
        self._episode_id = episode_id
        if episode_id not in WEATHER_RENDERERS:
            self._weather_line_pending=None
        self._scene_positions=positions
        self._prop_use_range=prop_use
        self._frame_timer.stop()
        self._clip = list(sequence)
        self._clip_presentation = presentation if self._clip else None
        self._clip_index = 0
        self._repeat = repeat
        if not self._clip:
            self._sync_desk_prop()
            self._return_to_rest()
            return
        self._show_frame()

    def _show_frame(self) -> None:
        self._frame, duration, self._offset = self._clip[self._clip_index]
        # The authored image is decoded before starting the frame's display
        # duration; a cold cache cannot silently shorten the held pose.
        self._art.pixmaps.get(self._frame)
        self._social_frame_prop()
        if self._scene_positions is not None:
            self.move(self._scene_positions[self._clip_index])
        elif self._wandering:
            i = self._clip_index - self._wander_enter_len
            if i < 0:
                a = b = self._wander_start
                t = 0.
            elif i < self._wander_out_len:
                a, b = self._wander_start, self._wander_target
                t = (i + 1) / self._wander_out_len
            elif i < self._wander_out_len + self._wander_back_len:
                a, b = self._wander_target, self._wander_home
                t = (i - self._wander_out_len + 1) / self._wander_back_len
            else:  # sit-down occurs at the anchor, not in a sliding pose
                a = b = self._wander_home
                t = 0.
            pos = a + QPoint(round((b.x()-a.x())*t), round((b.y()-a.y())*t))
            self.move(self._bounded(pos,self._wander_screen))
        self._sync_desk_prop()
        self._hover_update()
        self.update()
        if self._weather_line_pending is not None and self._clip_index==len(self._clip)-1:
            self._maybe_weather_line()
        if self._wandering and not self._wander_spoke and self._wander_look_range and self._wander_look_range[0]<=self._clip_index<self._wander_look_range[1]:
            self._wander_spoke=True
            self._say_scene_line(("这里走走就好，喵。","停一下，看看周围。","伸展一下腿也不错。"))
        if (self._episode_id=="read" and not self._episode_scene_spoke
                and self._art.seat_groups.get(self._frame) in ("read","episode_read_hold")):
            self._episode_scene_spoke=True
            self._say_scene_line(("读到一半啦。","我先慢慢看几页。","安安静静读一会儿。"),chance=.7)
        if self.isVisible():
            self._frame_timer.start(duration)

    def _advance_frame(self) -> None:
        if not self._clip:
            return
        self._clip_index += 1
        if self._clip_index < len(self._clip):
            self._show_frame()
        elif self._repeat:
            self._clip_index = 0
            self._show_frame()
        else:
            if self._wandering:
                self._stop_wander(rest=False, return_home=True)
            finished_meal = self.is_showing_meal()
            self._clip = []
            self._clip_presentation = None
            self._scene_positions=None
            self._prop_use_range=None
            self._sync_desk_prop()
            phase=self._social_clip_phase
            self._social_clip_phase=None
            if phase and self._social_finished_clip(phase):
                return
            finished_episode = self._episode_id
            self._episode_id = None
            if finished_episode is not None:
                now = time.monotonic()
                self._episode_director.finished(now=now)
                if (finished_episode in _SOCIAL_JOURNAL_BEHAVIORS and self._episode_journal_id
                        and self._on_journal):
                    self._on_journal("behavior",finished_episode,self._episode_journal_id)
                self._episode_journal_id=None
                self._settling_until = max(self._settling_until, now + 12.)
                self._defer_wander(now,minimum=35.)
                self._nap_not_before = max(self._nap_not_before, now + 15.)
            if self._leave_after_clip:
                # The job can settle while an authorized meal is playing.
                if finished_meal:
                    self._rest = 'sleep' if self._life_activity=='nap' else 'sitting'
                else:
                    self._rest = self._leave_after_clip
                self._leave_after_clip = None
            self._return_to_rest()

    def is_sleeping(self) -> bool:
        """The actual rendered resting state, not a save-file statistic."""
        return self._rest == "sleep"

    def _schedule_awake(self, now: float, *, deliberate=False) -> None:
        self._nap_not_before = self._nap_rhythm.next_awake_check(self._life_preference, now=now)
        if deliberate and self._daily is not None and self._life_routine and self._daily.should_rest():
            self._nap_not_before=max(self._nap_not_before,now+900.)

    def _natural_nap_due(self, now: float, elapsed: float) -> bool:
        if self.is_sleeping():
            return False
        if self._life_activity == "nap":
            return True
        # This is only a gentle decision in an eligible quiet moment, not a
        # countdown that forces naps; the director's duration uses local hour.
        if (not self._life_auto or self._quiet or self._life_activity or self._life_hungry
                or self._ambient_pending is not None or self._ambient_events or self.social_is_active()
                or self._episode_id is not None or self._visitor_layer.active() or self._wandering
                or elapsed < 122 or now < self._direct_until or now < self._settling_until):
            return False
        choose, self._nap_not_before = self._nap_rhythm.natural_choice(
            self._nap_not_before, self._life_preference, now=now)
        return choose

    def _begin_nap(self, now: float) -> bool:
        first = not self.is_sleeping()
        if first:
            self._nap_turn_played=False
            self._nap_until = now + self._nap_rhythm.duration(self._life_preference)
            self._next_sleep_motion=now+random.uniform(9.,16.)
        self._rest = "sleep"
        self._glance = None
        return first

    def react(self, animation: str = "idle", text: str = "", *, action: str | None = None,
              receipt: dict | None = None) -> None:
        """Show a discrete expression; silence unsolicited speech by default."""
        if not self.isVisible() or self._dragging:
            return
        if self._social_touch_event is not None:
            event,snapshot=self._social_touch_event
            if self._social_touch_react(event,snapshot,action or self._active_action):
                return
            if event is not None:
                text=event.line
        if not self._ambient_callback:
            self._cancel_social("operation")
            self._cancel_visitor()
            self.cancel_episode()
            self._episode_director.suppress()
            self._stop_wander()
        context = action if action is not None else self._active_action
        name = str(animation).strip().lower().replace("-", "_")
        name = _ALIASES.get(name, name)
        self._leave_after_clip = None
        now = time.monotonic()
        was_sleeping=self.is_sleeping()
        if (was_sleeping and name != "sleep") or context == "wake":
            self._schedule_awake(now,deliberate=not self._ambient_callback)
        if not self._ambient_callback:
            self._user_activity = now
            self._direct_until = now + 1.5
            self._defer_wander(now,minimum=45.)
        if name in ("sleep", "sitting"):
            if name == "sleep":
                new_nap=self._begin_nap(now)
                if not self._ambient_callback:
                    # Gentle pats prolong a comfortable nap, not awaken her.
                    self._nap_until = max(self._nap_until, now + 30)
                self._show_nap_entry(new_nap)
            else:
                self._rest = "sitting"
                self._start_clip([])
        else:
            if not self._ambient_callback:
                # Return to the seat after a direct interaction instead of
                # abandoning the comfortable resting pose each time.
                if self._rest == "sitting" or (name == "feed" and _SEATED["feed"] in self._art.images):
                    self._leave_after_clip = "sitting"
                self._rest = "standing"
            seated = _SEATED.get(name)
            requested=str(animation).strip().lower()
            animation_action = ("eat" if name=="feed" else
                      "wake" if context=="wake" or requested=="wake" else
                      "pat" if context=="pat" or requested=="pat" else
                      "play" if context=="play" or requested=="play" else
                      "ear" if context=="ears" or requested=="ears" else
                      "read" if requested=="read" and self._life_activity=="read" else None)
            sequence=self._food_sequence((receipt or {}).get("food_id")) if animation_action=="eat" else self._art.seat_clips.get(animation_action)
            if animation_action=="wake":
                sequence=self._nap_exit() or sequence
            elif animation_action=="eat" and was_sleeping:
                sequence=self._nap_exit()+list(sequence or ())
            presentation="meal" if animation_action=="eat" and self._is_meal_receipt(receipt) else None
            if sequence:
                self._leave_after_clip="sitting"
                self._rest="standing"
                self._start_clip(sequence,presentation=presentation)
            elif name=="feed" and self._leave_after_clip=="sitting" and seated in self._art.images:
                # Only an eating-specific drawing is preferable to the
                # unrelated standing gestures if the eat strip is absent.
                self._start_clip([(seated,920,0.0)],presentation=presentation)
            else:
                self._start_clip(self._art.clips.get(name,self._art.clips["curious"]))
        if not self._ambient_callback:
            kind = {"pat":"heart","ears":"note","flower":"petal","tail":"heart","feed":"crumb"}.get(context, name)
            if kind in ("heart","note","petal","crumb","wave","jump","pleased","feed","failed"):
                self._spark_started, self._spark_kind = time.monotonic(), kind
                self._spark_timer.start()
            if text:
                self._bubble.say(str(text))

    def _idle_step(self) -> None:
        if not self.isVisible():
            return
        now = time.monotonic()
        elapsed = now - self._user_activity
        if self.social_is_active():
            self._social_tick()
            if self.social_is_active():
                self._idle_timer.start(950)
                return
        if self._visitor_layer.active():
            if not self._visitor_allowed():
                self._cancel_visitor()
            else:
                self._social_tick(allow_offer=False)
                self._idle_timer.start(1200)
                return
        if (self._press is not None or self._clip or self._bubble.isVisible() or self._quick.isVisible()
                or self._scene_blocked or self._ambient_events or self._ambient_pending is not None):
            self._social_tick(allow_offer=False)
            self._idle_timer.start(1300)
            return
        if self._maybe_visitor(now,elapsed):
            self._social_tick(allow_offer=False)
            self._idle_timer.start(1200)
            return
        if self._natural_nap_due(now, elapsed):
            new_nap=self._begin_nap(now)
            self._return_to_rest()
            self._emit("idle_sleep", ambient=True)
            # The synchronous state receipt may reset to sleep pose; run the
            # actual lie-down once, after the domain has mirrored its state.
            self._show_nap_entry(new_nap)
            self._social_tick(allow_offer=False)
        elif self._social_tick(allow_offer=self._life_auto and elapsed>=20. and self.can_idle_comment()):
            self._idle_timer.start(950)
            return
        elif self.is_sleeping():
            if self._life_activity!="nap" and now >= self._nap_until:
                # No speech/action callback here: an automatic wake is just a
                # change in how she is resting, not an event to reward.
                self._rest = "sitting"
                self._glance = None
                self._user_activity = now
                self._schedule_awake(now)
                self._defer_wander(now,minimum=60.)
                self._leave_after_clip = None
                curious = _SEATED["curious"]
                if self._quiet:
                    self._return_to_rest()
                elif self._nap_exit():
                    self._start_clip(self._nap_exit())
                elif self._art.seat_clips.get("wake"):
                    self._start_clip(self._art.seat_clips["wake"])
                elif curious in self._art.images:
                    self._start_clip([(curious, 820, 0.0)])
                else:
                    self._return_to_rest()
            elif not self._quiet:
                phases=self._nap_phases()
                if phases and len(phases[1])>1 and now>=self._next_sleep_motion:
                    self._next_sleep_motion=now+random.uniform(8.,18.)
                    turn=self._art.seat_clips.get("episode_sleep_turn",())
                    if (turn and not self._nap_turn_played and self._daily is not None and
                            self._life_routine and self._daily.phase()=="night" and random.random()<.18):
                        self._nap_turn_played=True
                        self._start_clip(turn)
                    else:
                        self._start_clip(phases[1])
                else:
                    self._dream_phase = (self._dream_phase + 1) % 6
                    self.update()
        elif elapsed >= 24 and self._rest != "sitting":
            self._rest = "sitting"
            self._glance = None
            self._return_to_rest()
        elif self._wander_eligible(now) and self._start_wander():
            self._idle_timer.start(2700)
            return
        elif self._rest == "sitting" and self._glance is None:
            action=self._life_activity or ("hungry" if self._life_hungry else "idle")
            if self._life_activity:
                if (not self._quiet and now>=self._next_activity_motion and
                        now>=self._direct_until and self._art.seat_clips.get(action)):
                    self._next_activity_motion=now+self._activity_gap()
                    if action=="shop" and self._life_activity=="shop" and not self._last_shopwrap and self._valid_triphase("shopwrap"):
                        phases=triphase(self._art.seat_clips,"shopwrap")
                        self._last_shopwrap=True
                        self._start_clip([f for phase in phases for f in phase])
                    elif action=="read" and self._life_activity=="read" and not self._last_read_funny and self._valid_triphase("read_funny"):
                        phases=triphase(self._art.seat_clips,"read_funny")
                        self._last_read_funny=True
                        self._start_clip([f for phase in phases for f in phase])
                    else:
                        self._last_shopwrap=False
                        self._last_read_funny=False
                        self._start_clip(self._art.seat_clips[action])
            elif self._visible_idle_mood():
                # A readable emotional after-effect without occupying the
                # animation slot, obstructing real auto-care, or polling.
                self._return_to_rest()
            elif self._art.seat_clips.get(action):
                self._start_clip(self._art.seat_clips[action])
        elif self._rest == "standing" and self._glance is None:
            self._start_clip(self._art.clips["blink"])
        delay = (2500 if self._quiet else 950) if self.is_sleeping() else round(random.uniform(3300, 6300))
        self._idle_timer.start(delay)

    def _spark_tick(self) -> None:
        if not self.isVisible() or time.monotonic() - self._spark_started >= 0.76:
            self._spark_timer.stop()
            self._spark_kind = ""
        self.update()

    def _zone(self, point: QPointF) -> str | None:
        if self._social_hit(point):
            return "social_toy"
        if self._social_hit(point,ready_only=False):
            return "social_toy_moving"
        rect = self._target()
        if not rect.contains(point):
            return None
        im = self._art.images.get(self._frame)
        if im is None:
            return "pat" if rect.adjusted(25, 18, -25, -15).contains(point) else None
        x = min(im.width() - 1, max(0, int((point.x() - rect.x()) / rect.width() * im.width())))
        y = min(im.height() - 1, max(0, int((point.y() - rect.y()) / rect.height() * im.height())))
        if not im.hit(x, y):
            return None
        group = self._art.seat_groups.get(self._frame, "")
        # A small actual book hit target on the registered book drawings.
        # It is neither an overlay nor a fake extra input surface. The body
        # and book still support normal press-and-drag movement.
        if (self._life_social and not self._quiet and im.size()==QSize(480,540)
                and (self._life_activity=="read" or self._episode_id=="read")
                and group in ("read","episode_read_hold")
                and not (self._clip and self._clip_index<self._read_reply_frames)
                and 158<=x<=269 and 236<=y<=299):
            return "book"
        seated = self._frame[0] == -1 and not group.startswith("episode_walk_")
        b = self._art.seat_hit_layout.get(self._frame)
        if b is None:
            b = self._art.seat_layout.get(self._frame,im.rect()) if seated else self._art.standing
        bx, by = (x - b.x()) / max(1, b.width()), (y - b.y()) / max(1, b.height())
        fx, fy = (0.66, 0.18) if seated else (0.77, 0.20)
        if ((bx - fx) / .12) ** 2 + ((by - fy) / .077) ** 2 <= 1.0:
            return "flower"
        if by < 0.24 and (bx < .32 or bx > .70):
            return "ears"
        if bx > (.73 if seated else .80) and .40 < by < .74:
            return "tail"
        return "pat" if by < .66 else "play"

    def _look(self, point: QPointF) -> None:
        now=time.monotonic()
        if (self.social_is_active() or self._clip or self._visitor_layer.active() or
                self._life_activity or self._life_hungry or self._episode_id is not None or
                self._wandering or self._scene_blocked or self._ambient_pending is not None or
                self._ambient_events or now<self._direct_until or now<self._settling_until or
                self._bubble.isVisible() or self._quick.isVisible()):
            return
        if self._rest == "sitting" and not self._quiet:
            now = time.monotonic()
            key = _SEATED["curious"]
            if key in self._art.images and now >= self._next_seated_glance:
                self._next_seated_glance = now + 18
                self._start_clip([(key, 620, 0.0)],presentation="pointer_glance")
            return
        if self._rest != "standing":
            return
        if self._quiet:
            if self._glance is not None:
                self._glance = None
                self._return_to_rest()
            return
        dx = point.x() - self.width() * 0.50
        dy = point.y() - self.height() * 0.34
        if math.hypot(dx, dy) < 16 * self._scale:
            key = None
        else:
            # 16 view tiles are laid out clockwise from north in the atlas.
            theta = math.atan2(dx, -dy) % (2 * math.pi)
            k = round(theta * 8 / math.pi) % 16
            key = (9 + k // 8, k % 8)
        if key != self._glance:
            self._glance = key
            self._return_to_rest()

    def leaveEvent(self, event) -> None:
        self._clear_hover()
        if not self._dragging:
            self.unsetCursor()
            self._glance = None
            if not self.social_is_active() and not self._clip and not self._visitor_layer.active():
                self._return_to_rest()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        self._clear_hover()
        zone = self._zone(event.position())
        if zone is None:
            event.ignore()
            return
        button=event.button()
        if zone=="social_toy_moving" and button==_MOUSE.LeftButton:
            # Rapid taps on the visible in-flight toy do not complete extra
            # rounds, accidentally count as touching her, or move the pet.
            event.accept()
            return
        if zone=="social_toy" and button==_MOUSE.LeftButton:
            self._social_toy_press=(self._social_token,event.globalPosition().toPoint(),time.monotonic(),True)
            self._press=event.globalPosition().toPoint()
            self._press_zone=zone
            self._dragging=False
            self._hold_triggered=False
            self._social_touch_capture=None
            self._user_activity=time.monotonic()
            event.accept()
            return
        # Capture the exact busy/held-art state before existing consequences.
        # No mood or relationship changes on press alone.
        if button==_MOUSE.LeftButton:
            self._social_touch_capture=self._social_busy_snapshot()
            group=self._art.seat_groups.get(self._frame,"")
            self._social_read_resume=(self._episode_id=="read" and group in ("read","episode_read_hold")
                                      and self._life_social)
        else:
            if not (button==_MOUSE.RightButton and self.social_menu_session()):
                self._cancel_social("operation")
            self._cancel_visitor()
            self.cancel_episode()
            self._episode_director.suppress()
        if button == _MOUSE.LeftButton:
            self._stop_wander()
            self._quick.dismiss()
            self._hold_triggered = False
            self._press = event.globalPosition().toPoint()
            self._hold_timer.start(650)
            self._last_drag_global = self._press
            self._start_pos = self.pos()
            self._dragging = False
            self._drag_screen = self._get_screen(self._press)
            self._press_zone = zone
            self._bubble.dismiss()
            self._user_activity = time.monotonic()
            event.accept()
        elif event.button() == _MOUSE.MiddleButton:
            self.show_quick_actions()
            event.accept()
        elif event.button() == _MOUSE.RightButton:
            self._stop_wander()
            self._quick.dismiss()
            self._user_activity = time.monotonic()
            self._bubble.dismiss()
            self._on_menu(event.globalPosition().toPoint())
            event.accept()
        else:
            event.ignore()

    def mouseMoveEvent(self, event) -> None:
        g = event.globalPosition().toPoint()
        if self._press is not None and getattr(self,"_press_zone","")=="social_toy":
            if self._social_toy_press is not None:
                token,start,when,valid=self._social_toy_press
                self._social_toy_press=(token,start,when,valid and
                                        (g-start).manhattanLength()<max(6,QApplication.startDragDistance()))
            # Moving a clicked toy never drags the desktop/window.
            event.accept()
            return
        if self._press is not None and event.buttons() & _MOUSE.LeftButton:
            delta = g - self._press
            if self._dragging or delta.manhattanLength() >= max(6, QApplication.startDragDistance()):
                if not self._dragging:
                    self._cancel_social("drag")
                    self._social_touch_capture=None
                    self._social_read_resume=False
                    self._cancel_visitor()
                    self.cancel_episode(return_home=False)
                    self._episode_director.suppress()
                    self._hold_timer.stop()
                    self._hold_triggered = False
                    self._quick.dismiss()
                    self._bubble.dismiss()
                    self.setCursor(Qt.CursorShape.ClosedHandCursor)
                    self._glance = None
                    self._dragging = True
                    self._sync_desk_prop()
                    # Picking her up moves her, not orders her to run.
                    self._leave_after_clip=None
                    if self._life_activity=="nap":
                        self._rest="sleep"
                    elif self._life_activity in ("read","garden","shop"):
                        self._rest="sitting"
                    self._start_clip([])
                self._last_drag_global = g
                self._drag_screen = self._get_screen(g)
                self.move(self._bounded(self._start_pos + delta, self._drag_screen))
                event.accept()
                return
        if self._zone(event.position()) is not None:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            if not event.buttons():
                self._hover_track(event.position())
                self._look(event.position())
            else:
                self._clear_hover()
        else:
            self._clear_hover()
            self.unsetCursor()
        event.ignore()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != _MOUSE.LeftButton or self._press is None:
            event.ignore()
            return
        dragging, zone = self._dragging, self._press_zone
        if zone=="social_toy":
            pressed=self._social_toy_press
            self._social_toy_press=None
            self._press=None
            self._hold_timer.stop()
            self._dragging=False
            self._user_activity=time.monotonic()
            if (pressed and pressed[3] and time.monotonic()-pressed[2]<=1.2
                    and self._social_hit(event.position())):
                self._social_click_toy(pressed[0])
            event.accept()
            return
        snapshot=self._social_touch_capture
        self._social_touch_capture=None
        press_point=QPoint(self._press)
        held = self._hold_triggered
        self._hold_timer.stop()
        self._hold_triggered = False
        self._press = None
        self._dragging = False
        self._user_activity = time.monotonic()
        if held and not dragging:
            self._social_read_resume=False
            self._episode_director.suppress()
            event.accept()
            return
        if not dragging and (
                (event.globalPosition().toPoint()-press_point).manhattanLength()>=max(6,QApplication.startDragDistance())
                or self._zone(event.position()) in (None,"social_toy","social_toy_moving")):
            self._social_read_resume=False
            event.ignore()
            return
        if dragging:
            self.unsetCursor()
            was_asleep = self._rest == "sleep"
            arranged_nap=self._life_activity=="nap"
            self._rest = "sleep" if arranged_nap else "sitting" if self._life_activity else "standing"
            self._leave_after_clip = None
            self._start_clip([])
            self._home_anchor = QPoint(self.pos())
            self._sync_desk_prop()
            self._on_position(self.x(), self.y())
            if was_asleep and not arranged_nap:
                self._emit("wake")
            screen = self._drag_screen
            if screen is not None and not self._life_activity:
                r = screen.availableGeometry()
                at_edge = min(abs(self.x() + 25 * self._scale - r.left()),
                              abs(self.x() + self.width() - 25 * self._scale - (r.right() + 1)),
                              abs(self.y() + self.height() - (r.bottom() + 1))) < 7
                if at_edge and self._user_activity - self._last_edge > 13:
                    self._last_edge = self._user_activity
                    self._emit("drag_edge")
        elif zone=="book":
            # This explicitly visual action never calls GameState.interact:
            # it earns no coins, play receipt or invented journal event.
            if self._zone(event.position())=="book" and snapshot is not None:
                answer=self._social.decide_touch("book",snapshot)
                self._social_touch_react(answer,snapshot,"book")
            self._social_read_resume=False
        elif snapshot is not None and snapshot.busy=="eat":
            self._emit_social_touch(zone,zone,snapshot)
        elif self._life_activity=="nap":
            # Arranged naps are real domain jobs. A poke never implicitly
            # wakes/cancels/settles them; the explicit activity cancel does.
            self._emit_social_touch("pat" if zone=="pat" else "nap_touch",zone,snapshot)
        elif self._rest == "sleep":
            if zone in ("pat", "ears"):
                self._emit_social_touch("pat",zone,snapshot)
            else:
                self._rest = "standing"
                self._return_to_rest()
                self._emit_social_touch("wake",zone,snapshot)
        else:
            self._emit_social_touch(zone,zone,snapshot)
        event.accept()

    def event(self, event) -> bool:
        if event.type()==QEvent.Type.UngrabMouse and getattr(self,"_press_zone","")=="social_toy":
            self._social_toy_press=None
            self._press=None
        elif (event.type()==QEvent.Type.UngrabMouse and getattr(self,"_press",None) is not None
              and not getattr(self,"_dragging",False)):
            # A lost grab has no valid release and must not teach a habit or
            # leave the idle state permanently held.
            self._hold_timer.stop()
            self._press=None
            self._social_touch_capture=None
            self._social_read_resume=False
            self._episode_director.suppress()
        if event.type() == QEvent.Type.UngrabMouse and getattr(self, "_dragging", False):
            self._hold_timer.stop()
            self._press = None
            self._dragging = False
            self.unsetCursor()
            if self._life_activity=="nap":
                self._rest="sleep"
            elif self._life_activity in ("read","garden","shop"):
                self._rest="sitting"
            self._start_clip([])
            self._home_anchor = QPoint(self.pos())
            self._sync_desk_prop()
            self._on_position(self.x(), self.y())
        return super().event(event)

    def _heart(self, p: QPainter, x: float, y: float, r: float) -> None:
        path = QPainterPath(QPointF(x, y + r * .85))
        path.cubicTo(x - r * 1.8, y - r * .23, x - r * .65, y - r * 1.49, x, y - r * .60)
        path.cubicTo(x + r * .65, y - r * 1.49, x + r * 1.8, y - r * .23, x, y + r * .85)
        p.drawPath(path)

    def _wardrobe(self,p):
        item=self._life_wearable
        if (item not in ("leaf_pin","amber_scarf","night_bow","star_clip","daisy_bow") or self._frame[0] in (1,2,4,9,10)
                or self._art.seat_groups.get(self._frame) in _MOVEMENT_GROUPS
                or self._art.seat_groups.get(self._frame,"").startswith("episode_nap_")
                or (self._frame in self._art.seat_hit_layout and self._art.seat_groups.get(self._frame) in _V4_GROUPS)):
            return
        target=self._target()
        x,y,w,h=(target.x()/self._scale,target.y()/self._scale,
                 target.width()/self._scale,target.height()/self._scale)
        seated=self._frame[0]==-1
        if self._frame in self._art.seat_layout:
            anchor=self._art.seat_layout[self._frame]
            image=self._art.images[self._frame]
            sx,sy=w/image.width(),h/image.height()
            x+=anchor.x()*sx;y+=anchor.y()*sy
            w=anchor.width()*sx;h=anchor.height()*sy
        # The existing sunflower pin on the right ear is never covered.
        ax=x+w*(.22 if seated else .32); ay=y+h*(.17 if seated else .20)
        art=self._art.life_icons.get(item)
        if art and not art.isNull():
            ratio=min(14/ art.width(),15/art.height())
            ww,hh=art.width()*ratio,art.height()*ratio
            p.save();p.translate(ax,ay);p.rotate(-8 if item=="night_bow" else -3)
            p.drawPixmap(QRectF(-ww/2,-hh/2,ww,hh),art,QRectF(art.rect()))
            p.restore()
            return
        if item in ("star_clip","daisy_bow"):
            # The new accessories require their actual authored art;
            # never substitute the old generic bow or leaf.
            return
        if item=="amber_scarf":
            cx=x+w*(.44 if seated else .50);cy=y+h*(.42 if seated else .48)
            scarf=QPainterPath(QPointF(cx-8,cy-3))
            scarf.cubicTo(cx-9,cy+3,cx+8,cy+6,cx+10,cy-1)
            scarf.cubicTo(cx+10,cy+3,cx+6,cy+8,cx-6,cy+5)
            scarf.closeSubpath()
            p.setPen(QPen(QColor("#a16238"),.65));p.setBrush(QColor("#d69b54"));p.drawPath(scarf)
            p.setBrush(QColor("#edb264"))
            p.drawRoundedRect(QRectF(cx+4,cy+3,5,13),1.3,1.3)
            p.setPen(QPen(QColor("#b37842"),.8))
            for i in range(2):p.drawLine(QPointF(cx+4+i*3,cy+13),QPointF(cx+4+i*3,cy+16))
        elif item=="leaf_pin":
            p.save();p.translate(ax,ay);p.rotate(-35)
            p.setPen(QPen(QColor("#607650"),.7));p.setBrush(QColor("#9bb677"))
            path=QPainterPath(QPointF(-6,3))
            path.cubicTo(-2,-6,3,-8,9,-2)
            path.cubicTo(5,4,-1,6,-6,3)
            p.drawPath(path)
            p.drawLine(QPointF(-4,3),QPointF(7,-2));p.restore()
        else:
            p.save();p.translate(ax,ay);p.rotate(-12)
            p.setPen(QPen(QColor("#5f5f89"),.7));p.setBrush(QColor("#9090b9"))
            for sign in (-1,1):
                wing=QPainterPath(QPointF(0,0))
                wing.cubicTo(sign*13,-10,sign*12,9,0,2)
                wing.closeSubpath();p.drawPath(wing)
            p.setBrush(QColor("#c3b7d4"));p.drawEllipse(QRectF(-2.5,-2.5,5,5));p.restore()

    def _life_prop(self,p):
        activity=self._life_activity
        desired=_LIFE_POSES.get(activity if activity else "hungry" if self._life_hungry else "")
        # Authored social scenes can already hold their own prop/book.
        animation_group=self._art.seat_groups.get(self._frame)
        if isinstance(animation_group,str) and animation_group.startswith("social_"):
            return
        # Full-body activity poses already hold their prop.
        if desired is not None and (self._frame==desired or animation_group==(activity or "hungry")):
            return
        # Little props occupy a margin near her feet, never a window or panel.
        if not activity and (not self._life_hungry or self.is_sleeping()):
            return
        x,y=30,160
        p.save();p.translate(x,y)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(100,76,45,40));p.drawEllipse(QRectF(-13,11,27,4))
        pm=self._art.life_props.get(activity)
        if pm and not pm.isNull():
            scale=min(30/pm.width(),35/pm.height())
            ww,hh=pm.width()*scale,pm.height()*scale
            p.drawPixmap(QRectF(-ww/2,14-hh,ww,hh),pm,QRectF(pm.rect()))
            p.restore()
            return
        if activity=="read":
            p.setBrush(QColor("#ab845e"));p.drawRoundedRect(QRectF(-13,-9,26,22),3,3)
            p.setBrush(QColor("#f7e5b9"));p.drawRoundedRect(QRectF(-11,-10,22,20),2,2)
            p.setPen(QPen(QColor("#bb9d70"),.85))
            p.drawLine(QPointF(0,-10),QPointF(0,9))
            for u in (-9,2):
                for v in (-5,0,5):p.drawLine(QPointF(u,v),QPointF(u+7,v))
        elif activity=="garden":
            p.setBrush(QColor("#8bb6a1"));p.drawRoundedRect(QRectF(-10,-3,18,15),5,5)
            p.setPen(QPen(QColor("#719b88"),2))
            p.drawLine(QPointF(7,1),QPointF(16,-7))
            p.setBrush(Qt.BrushStyle.NoBrush);p.drawArc(QRectF(-16,-6,14,14),80*16,200*16)
            p.setPen(Qt.PenStyle.NoPen);p.setBrush(QColor("#9ac5b3"));p.drawRoundedRect(QRectF(13,-9,7,4),1,1)
        elif activity=="shop":
            p.setBrush(QColor("#d6a16b"))
            pot=QPainterPath(QPointF(-9,4));pot.lineTo(9,4);pot.lineTo(6,12);pot.lineTo(-6,12);pot.closeSubpath();p.drawPath(pot)
            p.setBrush(QColor("#ebbb86"));p.drawRoundedRect(QRectF(-11,1,22,5),2,2)
            p.setPen(QPen(QColor("#779254"),1.5));p.drawLine(QPointF(0,2),QPointF(0,-11))
            p.setPen(Qt.PenStyle.NoPen);p.setBrush(QColor("#edbb58"))
            for i in range(6):
                p.save();p.translate(0,-13);p.rotate(i*60);p.drawEllipse(QRectF(-2,-8,4,6));p.restore()
            p.setBrush(QColor("#ad773e"));p.drawEllipse(QRectF(-4,-17,8,8))
        elif activity=="nap":
            moon=QPainterPath()
            moon.addEllipse(QRectF(-10,-8,19,19))
            cut=QPainterPath();cut.addEllipse(QRectF(-3,-10,16,16))
            moon=moon.subtracted(cut)
            p.setBrush(QColor("#e6c98f"));p.drawPath(moon)
        else:
            # Empty little feeding bowl instead of a numeric hunger meter.
            p.setBrush(QColor("#d19f74"))
            shape=QPainterPath(QPointF(-13,0))
            shape.cubicTo(-12,11,12,11,13,0);shape.closeSubpath();p.drawPath(shape)
            p.setBrush(QColor("#f0d1a7"));p.drawEllipse(QRectF(-13,-5,26,9))
            p.setBrush(QColor("#a47e58"));p.drawEllipse(QRectF(-10,-3,20,5))
            p.setBrush(QColor("#f5d19b"));p.drawEllipse(QRectF(-5,3,3,3))
            p.drawEllipse(QRectF(2,3,3,3))
        p.restore()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(_AA)
        p.setRenderHint(_SMOOTH)
        pix = self._art.pixmaps.get(self._frame)
        if pix and not pix.isNull():
            p.drawPixmap(self._target(), pix, QRectF(pix.rect()))
        else:
            # Interactive placeholder if the distributable has lost its atlas.
            p.save()
            p.scale(self._scale, self._scale)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_GOLD)
            for j in range(10):
                theta = j * 2 * math.pi / 10
                p.drawEllipse(QPointF(87 + 35 * math.cos(theta), 89 + 35 * math.sin(theta)), 13, 13)
            p.setBrush(_INK)
            p.drawEllipse(QPointF(87, 89), 28, 28)
            p.setBrush(_BG)
            p.drawEllipse(QPointF(78, 85), 3, 4)
            p.drawEllipse(QPointF(96, 85), 3, 4)
            p.restore()
        # A real local toy layered directly into the same pet's artwork.
        # No independent interactive overlay: default transparent areas stay
        # transparent, actual toy pixels are the only extra hit region.
        prop=self._social_rect()
        if not prop.isEmpty():
            pm,_mask=self._art.social_props[self._social_toy]
            p.drawPixmap(prop,pm,QRectF(pm.rect()))
        p.scale(self._scale, self._scale)
        self._wardrobe(p)
        self._life_prop(p)
        if self._rest == "sleep" and not self._quiet and self._nap_phases() is None:
            p.setPen(QColor("#957cbd"))
            for i in range(2):
                f = QFont("Segoe UI Semibold")
                f.setPixelSize(11 + i * 4)
                p.setFont(f)
                p.setOpacity(.60 + .08 * ((self._dream_phase + i) % 3))
                p.drawText(QPointF(115 + i * 11, 42 - i * 11 - self._dream_phase % 3), "z")
        if self._spark_kind:
            t = (time.monotonic() - self._spark_started) / 0.76
            if 0 <= t < 1:
                p.setPen(Qt.PenStyle.NoPen)
                p.setOpacity(min(1., t * 9, (1 - t) * 2.3))
                for i, dx in enumerate((-1, 1, 1)):
                    x = 87 + dx * (35 + (15 + i * 3) * t) + i * 4
                    y = 32 + 12 * i - t * (20 + i * 4)
                    r = 3.4 + (i % 2)
                    kind = self._spark_kind
                    p.setBrush(_ROSE if kind in ("heart","pleased") else _GOLD)
                    if kind in ("heart","pleased"):
                        self._heart(p, x, y, r)
                    elif kind == "crumb":
                        p.setBrush(QColor("#d1975e"))
                        p.drawEllipse(QPointF(x,y+9),r*.52,r*.45)
                    elif kind == "note":
                        p.setBrush(QColor("#c9a067"))
                        p.drawEllipse(QPointF(x,y),r,r*.65)
                        p.setPen(QPen(QColor("#c9a067"),1.2))
                        p.drawLine(QPointF(x+r*.8,y),QPointF(x+r*.8,y-r*2))
                        p.drawLine(QPointF(x+r*.8,y-r*2),QPointF(x+r*1.8,y-r*1.6))
                        p.setPen(Qt.PenStyle.NoPen)
                    elif kind == "petal":
                        p.save();p.translate(x,y);p.rotate(25*i-40);p.setBrush(QColor("#e8bf6c"))
                        p.drawEllipse(QRectF(-r*.7,-r*1.3,r*1.4,r*2.6));p.restore()
                    else:
                        spark = QPainterPath(QPointF(x, y - r))
                        spark.lineTo(x + 1.4, y - 1.5)
                        spark.lineTo(x + r, y)
                        spark.lineTo(x + 1.4, y + 1.5)
                        spark.lineTo(x, y + r)
                        spark.lineTo(x - 1.4, y + 1.5)
                        spark.lineTo(x - r, y)
                        spark.lineTo(x - 1.4, y - 1.5)
                        spark.closeSubpath()
                        p.drawPath(spark)
