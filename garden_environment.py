"""View-only garden environment. No ecology mutation, network, or save-schema changes."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
import json
import math
import os
from pathlib import Path
import tempfile

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QBrush, QRadialGradient, QPixmap

PART_LABELS = {"dawn":"清晨", "day":"白日", "evening":"暮光", "night":"月夜"}
WEATHER_LABELS = {"clear":"晴", "partly_cloudy":"多云", "overcast":"阴", "fog":"雾",
    "drizzle":"小雨", "rain":"雨", "snow":"雪", "thunder":"雷雨", "unknown":"天气未启用"}
WET = ("drizzle", "rain", "thunder")


@dataclass(frozen=True)
class VisualPreferences:
    # Existing V3 visual behavior is the default, even for migrated old saves.
    follow: bool = False
    motion: bool = True

    @classmethod
    def load(cls, path):
        if path is None:
            return cls()
        try:
            with Path(path).open("r", encoding="utf-8") as inp:
                value = json.load(inp)
            if not isinstance(value, dict):
                return cls()
            return cls(value.get("follow") is True, value.get("motion", True) is not False)
        except (OSError, ValueError, TypeError):
            return cls()

    def save(self, path):
        if path is None:
            return True
        path = Path(path)
        temp = None
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                             prefix=".garden_visual_", delete=False) as out:
                temp = Path(out.name)
                json.dump({"follow":self.follow, "motion":self.motion}, out)
                out.flush()
            os.replace(temp, path)
            return True
        except OSError:
            return False
        finally:
            if temp is not None:
                try: temp.unlink(missing_ok=True)
                except OSError: pass


@dataclass(frozen=True)
class GardenEnvironment:
    follow: bool = False
    part: str = "day"
    kind: str = "unknown"
    thermal: str = "unknown"
    wind_band: str = "unknown"
    intensity: str = "none"
    motion: bool = True

    def caption(self):
        if not self.follow:
            return "景观：手动"
        label = WEATHER_LABELS[self.kind]
        if self.kind == "unknown":
            return f"景观：{PART_LABELS[self.part]} · 本地光照"
        if self.wind_band == "windy":
            label += " / 风"
        return f"景观：{PART_LABELS[self.part]} · {label}"

    def outdoor_theme(self):
        return {"dawn":"morning", "day":"morning", "evening":"evening", "night":"night"}[self.part]

    @property
    def moving(self):
        return self.follow and self.motion and (
            self.kind in ("partly_cloudy", "fog", "drizzle", "rain", "snow", "thunder")
            or self.wind_band == "windy")

    @property
    def indoor_moving(self):
        return self.follow and self.motion and (self.kind in (*WET, "snow", "partly_cloudy", "fog") or self.wind_band == "windy")


def environment(prefs: VisualPreferences, weather=None, now=None):
    """Strictly use a fresh provider view. No location inference or clock/network I/O."""
    if not prefs.follow:
        return GardenEnvironment(motion=prefs.motion)
    now = datetime.now() if now is None else now
    hour = now.hour
    part = "dawn" if 5 <= hour < 8 else "day" if 8 <= hour < 17 else "evening" if 17 <= hour < 20 else "night"
    if not isinstance(weather, Mapping) and callable(getattr(weather, "as_dict", None)):
        weather = weather.as_dict()
    if not isinstance(weather, Mapping) or weather.get("freshness") != "fresh":
        return GardenEnvironment(True, part, motion=prefs.motion)
    kind = weather.get("kind")
    if kind not in WEATHER_LABELS:
        kind = "unknown"
    thermal = weather.get("thermal")
    wind = weather.get("wind_band")
    intensity = weather.get("intensity")
    return GardenEnvironment(True, part, kind,
            thermal if thermal in ("cold","cool","mild","hot") else "unknown",
            wind if wind in ("calm","breeze","windy") else "unknown",
            intensity if intensity in ("none","light","moderate","heavy") else "none",
            prefs.motion)


def _texture(cache, path):
    if path not in cache:
        cache[path] = QPixmap(str(path)) if path.is_file() else QPixmap()
    return cache[path]


def outdoor_backdrop(root, env, cache, manual_theme):
    """Choose a compatible full illustration; no long crossfade of drifting fences."""
    theme = env.outdoor_theme() if env.follow else manual_theme
    base = root / ("backdrop.png" if theme == "morning" else f"backdrop_{theme}.png")
    candidate = None
    if env.follow:
        if env.kind == "snow": candidate = "backdrop_v4_snow.png"
        elif theme != "night" and env.kind in WET: candidate = "backdrop_v4_rain.png"
        elif theme != "night" and env.kind in ("overcast", "fog"): candidate = "backdrop_v4_cloudy.png"
        elif env.part == "dawn": candidate = "backdrop_v4_dawn.png"
    if candidate:
        supplied = _texture(cache, root/candidate)
        if not supplied.isNull():
            return supplied, candidate
    supplied = _texture(cache, base)
    if supplied.isNull():
        supplied = _texture(cache, root/"backdrop.png")
        return supplied, None
    return supplied, base.name


def _outdoor_tint(env, variant):
    """Small correction only on the background layer, never obscure plants or UI."""
    if not env.follow:
        return QColor(0, 0, 0, 0)
    if env.part == "night":
        if variant == "backdrop_v4_snow.png":
            return QColor(48,64,117,112)
        return QColor(35,53,89,25) if env.kind in WET or env.kind=="overcast" else QColor(0,0,0,0)
    if env.part == "evening" and variant and variant.startswith("backdrop_v4"):
        return QColor(255,172,111,22)
    if env.kind in WET and variant != "backdrop_v4_rain.png":
        return QColor(86,106,133,32)
    if env.kind in ("overcast","fog") and variant != "backdrop_v4_cloudy.png":
        return QColor(130,148,151,30)
    if env.thermal == "hot" and env.kind in ("unknown","clear","partly_cloudy"):
        return QColor(248,199,115,13)
    return QColor(0,0,0,0)


def _fraction(i, salt):
    """Stable, stateless distribution (no random/game state interference)."""
    return (math.sin((i+1)*12.9898 + salt*78.233)*43758.5453) % 1.0


def _point(rect, x,y):
    return QPointF(rect.x()+rect.width()*x, rect.y()+rect.height()*y)


def _ellipse(p, center, rx, ry, color):
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    p.drawEllipse(center,rx,ry)


def _gradient(p, rect, center, radius, color):
    g=QRadialGradient(center,max(1.,radius));g.setColorAt(0,color)
    edge=QColor(color);edge.setAlpha(0);g.setColorAt(1,edge)
    p.setBrush(QBrush(g));p.setPen(Qt.PenStyle.NoPen);p.drawEllipse(center,radius,radius*.58)


def paint_outdoor_atmosphere(painter, rect, env, variant, seconds):
    """Far layer: clouds, subtle wet lawn, perimeter mist/snow; never touches grid."""
    if not env.follow:
        return
    tint = _outdoor_tint(env, variant)
    if tint.alpha():
        painter.fillRect(rect,tint)
    p=painter; p.save()
    try:
        s=max(.7,rect.width()/500.)
        t=seconds if env.motion else 0.0
        if env.kind=="partly_cloudy":
            for i in range(3):
                x=.12+i*.35+math.sin(t*.10+i*1.6)*.10
                _gradient(p,rect,_point(rect,x,.22+i*.25),rect.width()*.29,QColor(59,73,89,24))
        elif env.kind in WET:
            # Small puddles only around the perimeter, not new terrain or water resources.
            for i in range(3 if env.kind=="drizzle" else 6):
                x=.10+i*.15; y=.095 if i%2 else .93
                center=_point(rect,x,y)
                _ellipse(p, center, 10*s + _fraction(i,2)*11*s, 2.3*s, QColor(118,158,167,75))
                p.setPen(QPen(QColor(223,238,232,100),.85*s));p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(center, (7+_fraction(i,1)*5)*s, 1.5*s)
            # Fine, translucent rainfall. Draw behind all functional sprites/labels.
            count=24 if env.kind=="drizzle" else 46 if env.kind=="rain" and env.intensity!="heavy" else 65
            pen=QPen(QColor(215,233,235,114 if env.kind=="drizzle" else 134), .68*s)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap);p.setPen(pen)
            for i in range(count):
                y=(_fraction(i,8)+t*(.19+_fraction(i,2)*.12))%1.
                x=(_fraction(i,6)-t*.025)%1.
                a=_point(rect,x,y)
                p.drawLine(a, QPointF(a.x()-2.6*s,a.y()+(5+5*_fraction(i,4))*s))
        elif env.kind=="snow":
            for i in range(37):
                y=(_fraction(i,4)+t*(.019+_fraction(i,3)*.023))%1.
                x=(_fraction(i,3)+.015*math.sin(t*.7+i))%1.
                r=(.65+1.4*_fraction(i,3))*s
                _ellipse(p,_point(rect,x,y),r,r,QColor(252,254,255,157))
        elif env.kind=="fog":
            for side in (0.,1.):
                for i in range(2):
                    _gradient(p,rect,_point(rect,.17+.65*i+.035*math.sin(t*.12+i),side),rect.width()*.42,QColor(221,228,221,81))
        if env.wind_band=="windy":
            for i in range(7):
                x=(_fraction(i,12)+t*.095)%1.
                y=.065+_fraction(i,1)*.84+.012*math.sin(t*1.7+i)
                q=_point(rect,x,y)
                p.save();p.translate(q);p.rotate(22+math.sin(i+t*2)*45)
                leaf=QPainterPath(QPointF(-6*s,0));leaf.quadTo(QPointF(1*s,-3*s),QPointF(4*s,0))
                leaf.quadTo(QPointF(0,3*s),QPointF(-6*s,0));p.fillPath(leaf,QColor(100,137,70,142));p.restore()
    finally: p.restore()


def paint_water_ripple(painter, surface: QRectF, env, seconds, index):
    if not env.follow or env.kind not in WET:
        return
    # The water surface is the upper face of an existing basin/pond sprite.
    t=seconds if env.motion else 0.
    center=surface.center()
    scale=surface.width()
    p=painter;p.save()
    try:
        p.setBrush(Qt.BrushStyle.NoBrush)
        for j in range(2):
            phase=(t*.68+j*.5 + index*.13)%1.
            pen=QPen(QColor(226,245,247,round(120*(1.-phase))),.8)
            p.setPen(pen);rx=scale*(.06+phase*.13)
            p.drawEllipse(QPointF(center.x()+(j-.5)*scale*.12,center.y()),rx,rx*.35)
    finally:p.restore()


def indoor_backdrop(root, env, cache):
    if not env.follow:
        return None,None
    # Dedicated illustrations remove baked-in sunlight under overcast and night.
    if env.part=="night": variant="room_v4_storm_night.png" if env.kind in (*WET,"snow","overcast","fog") else "room_v4_night.png"
    elif env.kind=="snow": variant="room_v4_snow.png"
    elif env.kind in WET: variant="room_v4_rain.png"
    elif env.kind in ("fog","overcast"): variant="room_v4_cloudy.png"
    elif env.part=="evening": variant="room_v4_evening.png"
    else: variant=None
    if variant:
        pm=_texture(cache,root/"garden"/variant)
        if not pm.isNull():
            return pm,variant
    return None,None


def paint_indoor_atmosphere(p, rect, env, variant, seconds):
    if not env.follow:
        return
    # Fallback lighting is only a temporary safe visual when image asset is absent.
    # The proper authored cloudy/night variants are preferred.
    if variant is None:
        if env.part=="night":p.fillRect(rect,QColor(32,39,78,124))
        elif env.kind in (*WET,"fog","overcast"):p.fillRect(rect,QColor(87,114,128,39))
        elif env.part=="evening":p.fillRect(rect,QColor(249,163,108,28))
        elif env.part=="dawn":p.fillRect(rect,QColor(255,228,187,24))
        elif env.thermal=="hot":p.fillRect(rect,QColor(255,204,125,16))
    elif env.kind=="snow" and env.part!="night":
        p.fillRect(rect,QColor(205,224,241,28))
    elif env.part=="evening" and variant!="room_v4_evening.png":
        p.fillRect(rect,QColor(255,185,128,16))
    if env.kind not in (*WET,"snow","partly_cloudy","fog") and env.wind_band!="windy":
        return
    # Invariant-safe rectangles in the center panes only. Curtains, mullions,
    # shelf and interior are excluded, even if the authored background drifts a little.
    p.save()
    try:
        mask=QPainterPath()
        for xmin,xmax in ((.277,.327),(.356,.415),(.435,.497),(.518,.585),(.607,.673),(.696,.756),(.778,.817)):
            mask.addRect(QRectF(rect.x()+xmin*rect.width(),rect.y()+.209*rect.height(),
                               (xmax-xmin)*rect.width(),.141*rect.height()))
        p.setClipPath(mask,Qt.ClipOperation.IntersectClip)
        t=seconds if env.motion else 0.
        scale=max(.6,rect.width()/500.)
        if env.kind=="fog":
            p.fillRect(rect,QColor(208,222,221,68))
        if env.kind=="partly_cloudy":
            _gradient(p,rect,_point(rect,.48+.14*math.sin(t*.13),.24),
                      rect.width()*.32,QColor(73,91,117,28))
        if env.wind_band=="windy":
            for i in range(4):
                a=_point(rect,.28+(_fraction(i,2)+t*.021)%1.*.48,.21+_fraction(i,3)*.13)
                p.save();p.translate(a);p.rotate(20+math.sin(t*1.2+i)*40)
                leaf=QPainterPath(QPointF(-3*scale,0))
                leaf.quadTo(QPointF(0,-2*scale),QPointF(4*scale,0))
                leaf.quadTo(QPointF(0,2*scale),QPointF(-3*scale,0))
                p.fillPath(leaf,QColor(115,151,89,110));p.restore()
        if env.kind not in (*WET,"snow"):
            return
        for i in range(33 if env.kind=="snow" else 25 if env.kind=="drizzle" else 42):
            x=.26+.57*_fraction(i,4)
            y=.175+.20*((_fraction(i,8)+t*(.13 if env.kind=="snow" else .26))%1.)
            a=_point(rect,x+.003*math.sin(t+i),y)
            if env.kind=="snow":
                rr=(.65+1.05*_fraction(i,7))*scale
                _ellipse(p,a,rr,rr,QColor(246,254,255,177))
            else:
                p.setPen(QPen(QColor(234,249,247,150),.67*scale))
                p.drawLine(a,QPointF(a.x()-.7*scale,a.y()+4.0*scale))
                _ellipse(p,QPointF(a.x(),a.y()+4.3*scale),.9*scale,1.4*scale,QColor(230,244,248,135))
    finally:p.restore()
