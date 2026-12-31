"""A separate, explicitly opened scrapbook window for the desktop pet."""
from __future__ import annotations

import math
import time
from pathlib import Path
from collections.abc import Callable

from shiboken6 import isValid
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetrics, QLinearGradient,
                           QPainter, QPainterPath, QPen, QPixmap, QPolygonF)
from PySide6.QtWidgets import (QAbstractButton, QCheckBox, QDialog, QFrame, QGridLayout, QHBoxLayout,
                               QInputDialog, QLabel, QMenu, QMessageBox, QPushButton,
                               QScrollArea, QSizePolicy, QTabWidget, QVBoxLayout,
                               QWidget)

from state import BADGES, DECOR, DIARY, FLOWERS, POTS, SLOTS, GameState
import state as _model
from garden_scene import Art, GardenScene, MemoryArt, fitted
from garden_environment import VisualPreferences, environment
try:
    from garden_workshop import WorkshopWidget
    from garden_ecology import ecology_summary
except ImportError:
    WorkshopWidget=None
    ecology_summary=None

STYLE = """
QWidget#SundotGarden{background:#faf5e8;color:#493a2d;}
QWidget { font-family: "Microsoft YaHei UI", "Noto Sans CJK SC"; color:#493a2d; font-size:13px; }
QLabel[muted="true"]{color:#6f6956;}
QLabel[section="true"]{font-weight:700;font-size:15px;color:#454f32;}
QFrame#GardenNote{background:#f8efd8;border:1px solid #e8dbb8;border-radius:11px;}
QLabel#GardenPortrait{background:#ebe3c4;border-radius:18px;}
QLabel#NoteHeading{color:#74603c;font-size:10px;font-weight:700;}
QLabel[paper="true"]{color:#654a2c;}
QLabel[chip="true"]{background:#e8ead7;border-radius:6px;padding:2px 7px;color:#455332;font-size:11px;}
QPushButton{background:#fffaf0;border:1px solid #d9cfb2;border-radius:8px;padding:6px 11px;font-weight:600;min-height:19px;}
QPushButton:hover{background:#f8efda;border-color:#baaa7e;}
QPushButton:pressed{background:#e9dfc3;}
QPushButton:focus{border-color:#75814c;}
QPushButton:disabled{background:#eee9dc;color:#675f50;border-color:#ddd4c0;}
QPushButton[primary="true"]{background:#687749;border-color:#687749;color:#fffaf0;}
QPushButton[primary="true"]:hover{background:#59683d;}
QPushButton[primary="true"]:disabled{background:#e6e5d5;color:#686650;border-color:#ddd8c0;}
QTabWidget::pane{border:0;background:#faf5e8;}
QTabBar::tab{color:#5d6046;background:#eee9d8;border:1px solid transparent;border-radius:8px;padding:7px 14px;margin-right:6px;min-width:46px;}
QTabBar::tab:selected{background:#e2e8cf;color:#394627;border-color:#c9d2ad;font-weight:700;}
QTabBar::tab:hover:!selected{background:#f2ead6;}
QScrollArea{border:0;background:transparent;}
QWidget[page="true"]{background:#faf5e8;}
QScrollBar:vertical{width:9px;background:#f8f3e4;border-radius:4px;margin:2px;}
QScrollBar::handle:vertical{background:#d0c9a9;border-radius:4px;min-height:22px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0;}
QFrame[card="true"]{background:#fffaf0;border:1px solid #e5d9bb;border-radius:11px;}
QMenu{background:#fffaf0;border:1px solid #d7c69f;padding:4px;}
QMenu::item{padding:7px 16px;}
QMenu::item:selected{background:#e4ead3;color:#354529;}
"""


def _c(value: str) -> QColor:
    return QColor(value)


def _pen(p: QPainter, color: str, width: float = 1.) -> None:
    pen = QPen(_c(color), width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)


def _brush(p: QPainter, color: str) -> None:
    p.setBrush(_c(color))


def _ellipse(p: QPainter, x, y, w, h, color: str) -> None:
    p.setPen(Qt.PenStyle.NoPen)
    _brush(p, color)
    p.drawEllipse(QRectF(x, y, w, h))


def _box(p: QPainter, x, y, w, h, r, color: str, line: str | None = None) -> None:
    p.setPen(Qt.PenStyle.NoPen)
    if line:
        _pen(p, line)
    _brush(p, color)
    p.drawRoundedRect(QRectF(x, y, w, h), r, r)


def _line(p: QPainter, x, y, xx, yy, color, width: float = 1.5) -> None:
    _pen(p, color, width)
    p.drawLine(QPointF(x, y), QPointF(xx, yy))


def _leaf(p: QPainter, x, y, angle, scale, color) -> None:
    p.save()
    p.translate(x, y)
    p.rotate(angle)
    p.scale(scale, scale)
    path = QPainterPath(QPointF(0, 0))
    path.cubicTo(-2, -8, 7, -12, 14, -9)
    path.cubicTo(13, -2, 5, 2, 0, 0)
    p.setPen(Qt.PenStyle.NoPen)
    p.fillPath(path, QBrush(_c(color)))
    p.restore()


def _bloom(p: QPainter, kind: str, x, y, r) -> None:
    p.save()
    p.translate(x, y)
    count = {"sunflower": 12, "daisy": 11, "violet": 5, "poppy": 5, "bluebell": 6, "moonflower": 8}[kind]
    petal = FLOWERS[kind][1]
    for i in range(count):
        p.save()
        p.rotate(i * 360 / count)
        width = r * (.68 if count > 8 else .95)
        _ellipse(p, -width / 2, -.9 * r, width, .85 * r, petal)
        p.restore()
    dot = {"sunflower": "#79563a", "daisy": "#e2a644", "violet": "#f7d9a7",
           "poppy": "#79524e", "bluebell": "#eaf3fb", "moonflower": "#a896bb"}[kind]
    d = .66 if kind == "sunflower" else .37
    _ellipse(p, -r * d / 2, -r * d / 2, r * d, r * d, dot)
    if kind == "sunflower":
        for dx, dy in [(-.13, -.09), (.09, -.15), (.15, .09), (-.07, .14), (0., 0.)]:
            _ellipse(p, dx * r - .65, dy * r - .65, 1.3, 1.3, "#bd9253")
    p.restore()


def _plant(p: QPainter, kind: str | None, stage: int) -> None:
    """Draw centered in a 70×64 view box."""
    _ellipse(p, 14, 53, 42, 6, "#e5dfc2")
    if stage > 0 and kind:
        roof = 19 if stage >= 3 else 28 if stage == 2 else 33
        _line(p, 35, 42, 35, roof, "#668355", 2.3)
        _leaf(p, 34, 34, -167, .75, "#7d9c66")
        _leaf(p, 35, 36, -3, .72, "#92a969")
        if stage == 2:
            _ellipse(p, 30, 21, 10, 12, FLOWERS[kind][1])
            _leaf(p, 35, 33, -124, .49, "#7a985d")
        if stage >= 3:
            _bloom(p, kind, 35, roof - 2, 15 if kind == "sunflower" else 14)
    # Elliptical soil rim, warm terracotta with a painted-light edge.
    p.setPen(Qt.PenStyle.NoPen)
    body = QPolygonF([QPointF(19, 43), QPointF(51, 43), QPointF(47, 54), QPointF(23, 54)])
    _brush(p, "#c48a62")
    p.drawPolygon(body)
    _box(p, 17, 40, 36, 6, 2.5, "#d99e72")
    _ellipse(p, 20, 39, 30, 4.7, "#89664a")
    _line(p, 23, 47, 24, 50, "#e4b58a", 1.6)
    if stage >= 0 and kind and stage == 0:
        _ellipse(p, 31, 39, 4, 2.7, "#efd189")
        _ellipse(p, 36, 39.5, 3.6, 2.5, "#e7bd73")


def _decor(p: QPainter, key: str | None) -> None:
    """Illustrate props in a 48×46 view box, independent of platform fonts."""
    if not key:
        _line(p, 24, 16, 24, 30, "#9a9d78")
        _line(p, 17, 23, 31, 23, "#9a9d78")
        return
    color = DECOR[key][1]
    _ellipse(p, 5, 38, 38, 5, "#e9dfc0")
    if key == "bed":
        _ellipse(p, 5, 17, 38, 23, color)
        _ellipse(p, 9, 17, 30, 14, "#eed0bc")
        _ellipse(p, 15, 18, 17, 9, "#f7e4ce")
        _line(p, 10, 32, 15, 35, "#b78669")
    elif key == "ball":
        _ellipse(p, 9, 8, 32, 31, color)
        for idx in range(6):
            _pen(p, "#a66356", 1.1)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawArc(QRectF(13 + idx * 2.3, 10 + idx * 1.3, 22 - idx * 2, 22), 35 * 16, 191 * 16)
        _line(p, 26, 11, 13, 34, "#f2b3a0", 1.4)
        _line(p, 31, 14, 18, 37, "#f2b3a0", 1.4)
    elif key == "book":
        _box(p, 7, 13, 33, 25, 3, color, "#805b48")
        _box(p, 11, 12, 28, 20, 3, "#ebd6ad")
        _line(p, 24, 13, 24, 32, "#c4a778")
        for x in [13, 27]:
            for y in [18, 23, 27]:
                _line(p, x, y, x + 7, y, "#aa9570", 1.)
        _line(p, 33, 28, 33, 38, "#ad685a", 2.6)
    elif key == "lamp":
        _ellipse(p, 10, 9, 29, 29, "#f7e7b4")
        _box(p, 20, 21, 8, 17, 3, "#d2b381")
        _ellipse(p, 14, 37, 20, 4, "#b99f67")
        _ellipse(p, 8, 12, 32, 17, color)
        _ellipse(p, 15, 15, 5, 4, "#f6e0a1")
        _ellipse(p, 28, 17, 5, 4, "#f6e0a1")
    elif key == "bench":
        for x in (11, 35):
            _line(p, x, 15, x, 39, "#75664e", 2.8)
        _box(p, 7, 15, 34, 6, 2, color)
        _box(p, 7, 23, 34, 5, 2, color)
        _box(p, 6, 30, 37, 5, 2, "#c2c292")
    elif key == "bells":
        _line(p, 24, 7, 24, 15, "#887585", 1.4)
        _line(p, 11, 16, 37, 16, "#8e755f", 2.4)
        for i, x in enumerate([13, 20, 27, 34]):
            _line(p, x, 17, x, 23 + i * 2, "#9e8977", .85)
            _box(p, x - 1.8, 23 + i * 2, 3.6, 12 - i, 1.5, color)
        _ellipse(p, 21, 36, 6, 6, "#dfb178")
    elif key == "kettle":
        p.setBrush(Qt.BrushStyle.NoBrush)
        _pen(p, "#79a99b", 2.4)
        p.drawEllipse(QRectF(6, 13, 18, 22))
        _box(p, 13, 17, 23, 21, 7, color)
        _line(p, 33, 25, 43, 14, "#6fa598", 4.)
        _box(p, 37, 11, 8, 5, 1.5, "#8ec4b3")
        _line(p, 18, 17, 31, 17, "#5e8b80", 2)
    elif key == "stone":
        _ellipse(p, 6, 20, 36, 20, color)
        _ellipse(p, 10, 17, 28, 17, "#c4c6d3")
        _ellipse(p, 21, 20, 10, 10, "#f0e5ad")
        _ellipse(p, 25, 18, 8, 9, "#c4c6d3")


def _font(px: int, bold: bool = False) -> QFont:
    out = QFont("Microsoft YaHei UI")
    out.setPixelSize(px)
    out.setBold(bold)
    return out


def _text(p: QPainter, rect: QRectF, text: str, px: int, color: str,
          *, bold=False, align=None) -> None:
    font = _font(px, bold)
    p.setFont(font)
    _pen(p, color)
    label = QFontMetrics(font).elidedText(text, Qt.TextElideMode.ElideRight, round(rect.width()))
    p.drawText(rect, align or (Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), label)


class Hero(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(67)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        grad = QLinearGradient(0, 0, w, h)
        grad.setColorAt(0, _c("#fff6e2"))
        grad.setColorAt(1, _c("#e8e7c7"))
        p.setPen(QPen(_c("#d4c39a"),1.0))
        p.setBrush(QBrush(grad))
        p.drawRoundedRect(QRectF(0, 0, w, h), 14, 14)
        # The banner has a little constellation and a pressed sunflower.
        _ellipse(p, w-96, 4, 72, 57, "#e3ddab")
        _ellipse(p, w-95, 10, 55, 45, "#ead69e")
        for x, y in [(w-134, 19), (w-110, 49), (w-29, 20), (w-22, 49), (w-144, 49)]:
            _line(p, x-3, y, x+3, y, "#d9cb8a", .8)
            _line(p, x, y-3, x, y+3, "#d9cb8a", .8)
        _line(p, w-65, 57, w-62, 34, "#c0c78a", 2)
        _leaf(p, w-65, 58, 13, .89, "#bec88b")
        _leaf(p, w-63, 53, 185, .73, "#acba7e")
        _bloom(p, "sunflower", w-61, 33, 17)
        _text(p, QRectF(16, 6, w-145, 13), "SUNDOT  /  GARDEN JOURNAL", 10, "#8f6f40", bold=True)
        _text(p, QRectF(16, 20, w-140, 25), "Sundot 的小小庭院", 21, "#536745", bold=True)
        _text(p, QRectF(17, 45, w-141, 16), "收一粒光，给今天留一点花香。", 12, "#7a6546")


class PotTile(QAbstractButton):
    def __init__(self, index):
        super().__init__()
        self.index = index
        self.info: dict | None = None
        self.selected = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumSize(85, 101)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def sizeHint(self):
        return QSize(114, 101)

    def update_info(self, pp, selected):
        self.info = pp
        self.selected = selected
        title = (pp["name"] or FLOWERS[pp["kind"]][0]) if pp else f"{self.index + 1} 号空花盆"
        self.setAccessibleName(title)
        self.setToolTip(title + " · 点击选中")
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        line = "#7d8b55" if self.selected or self.hasFocus() else "#d9cda9"
        fill = "#f3f1da" if self.selected else "#fffaf0"
        _box(p, 1, 1, w-2, h-2, 10, fill, line)
        _text(p, QRectF(7, 3, 28, 13), f"{self.index+1:02}", 9, "#746b56", bold=True)
        pp = self.info
        stage = pp["stage"] if pp else -1
        p.save()
        p.translate(w/2-35, 0)
        _plant(p, pp["kind"] if pp else None, stage)
        p.restore()
        title = (pp["name"] or FLOWERS[pp["kind"]][0]) if pp else "待播种"
        align = Qt.AlignmentFlag.AlignCenter
        _text(p, QRectF(5, 59, w-10, 17), title, 12, "#4f5034", bold=True, align=align)
        _text(p, QRectF(5, 76, w-10, 13), ["空花盆", "种子", "嫩芽", "花苞", "开花"][stage+1],
              10, "#776c53", align=align)
        for i in range(4):
            _ellipse(p, w/2-14 + i*8, 92, 4, 4, "#8d9a67" if i <= stage else "#e4d9b9")


class DecorTile(QAbstractButton):
    def __init__(self, index, art=None):
        super().__init__()
        self.index = index
        self.art = art
        self.key = None
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumSize(101, 51)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def sizeHint(self):
        return QSize(148, 51)

    def update_prop(self, key):
        self.key = key
        self.setAccessibleName(DECOR[key][0] if key else f"空摆件位 {self.index+1}")
        self.setToolTip("点击选择摆件。已摆放的物品会从旧位置移过来。")
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        active = self.underMouse() or self.hasFocus()
        fill = "#f1f1db" if active else "#f9f3df" if self.key else "#f7f1de"
        _box(p, 1, 1, w-2, h-2, 8, fill, "#b1ba89" if active else "#ddd2b2")
        p.save()
        p.translate(3, 0)
        if self.key in _model.SHOP_ONLY_DECOR and self.art is not None:
            fitted(p,self.art.get(self.key),QRectF(1,2,44,42))
        else:
            _decor(p, self.key)
        p.restore()
        content = DECOR[self.key][0] if self.key else "空置"
        _text(p, QRectF(50, 8, w-56, 20), content, 12, "#4b5136", bold=bool(self.key))
        _text(p, QRectF(50, 26, w-56, 16), f"位置 {self.index+1}", 10, "#736b54")


def _label(text="", *, prop=None, wrap=False) -> QLabel:
    out = QLabel(text)
    out.setTextFormat(Qt.TextFormat.PlainText)
    if prop:
        out.setProperty(prop, True)
    if wrap:
        out.setWordWrap(True)
    return out


def _button(text, callback, *, primary=False) -> QPushButton:
    b = QPushButton(text)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.clicked.connect(callback)
    if primary:
        b.setProperty("primary", True)
    return b


def _scroll() -> tuple[QScrollArea, QWidget, QVBoxLayout]:
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    inner = QWidget()
    inner.setProperty("page", True)
    layout = QVBoxLayout(inner)
    layout.setContentsMargins(0, 8, 4, 4)
    layout.setSpacing(7)
    scroll.setWidget(inner)
    return scroll, inner, layout


class GardenWindow(QWidget):
    """Compact, user-opened window with garden, diary and collection pages."""

    def __init__(self, state: GameState, on_reaction: Callable[[str, str], None],
                 on_launch_game: Callable[[str], None], *, visual_settings_path=None):
        super().__init__(None, Qt.WindowType.Window)
        self.setObjectName("SundotGarden")
        self.setWindowTitle("Sundot · 小小庭院")
        self.setMinimumSize(490, 515)
        self.resize(568, 701)
        self.setStyleSheet(STYLE)
        self.state = state
        self.on_reaction = on_reaction
        self.on_launch_game = on_launch_game
        self._visual_settings_path=visual_settings_path
        self._visual_prefs=VisualPreferences.load(visual_settings_path)
        self._weather=None
        self._now_override=None
        self._selection = 0
        self._journal_sign = None
        self._catalog_sign = None
        self._album_sign = None
        self._art = Art(_plant, _decor, FLOWERS, DECOR)

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 10)
        root.setSpacing(8)
        root.addWidget(Hero())
        # View-only settings kept separate from the player's garden habitat.
        environment_row=QHBoxLayout()
        self.follow_environment=QCheckBox("跟随时间天气")
        self.follow_environment.setChecked(self._visual_prefs.follow)
        self.follow_environment.setToolTip("按本地时间和已启用的实时天气改变虚拟庭院景观，不会改变花期、库存、访客或生境。取消选中即恢复手动主题。")
        self.animate_environment=QCheckBox("动态")
        self.animate_environment.setChecked(self._visual_prefs.motion)
        self.animate_environment.setEnabled(self._visual_prefs.follow)
        self.animate_environment.setToolTip("关闭时仍保留时间与天气的静态景观，只关闭天气动态效果。")
        self.environment_caption=_label("",prop="chip")
        environment_row.addWidget(self.follow_environment)
        environment_row.addWidget(self.animate_environment)
        environment_row.addStretch()
        environment_row.addWidget(self.environment_caption)
        root.addLayout(environment_row)


        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        root.addWidget(self.tabs, 1)

        # First tab is the illustrated physical theatre. Existing quick
        # list-based care controls remain available in the separate tab.
        scene_scroll, _, sg = _scroll()
        self._scene_tab = scene_scroll
        self.tabs.addTab(scene_scroll, "小小庭院")
        headline = QHBoxLayout()
        headline.addWidget(_label("窗台 · 手工照料", prop="section"))
        headline.addStretch()
        self.stage_flower_count = _label("", prop="chip")
        headline.addWidget(self.stage_flower_count)
        headline.addWidget(_button("管理列表", self._open_management))
        sg.addLayout(headline)
        sg.setSpacing(5)
        self.scene = GardenScene(self._art, self._select, self._decor_menu, self._visit)
        sg.addWidget(self.scene, 1)
        care = QHBoxLayout()
        self.stage_pot_hint = _label("", prop="muted")
        care.addWidget(self.stage_pot_hint, 1)
        self.stage_plant = _button("选种子", self._seed_menu, primary=True)
        self.stage_water = _button("浇水", self._water, primary=True)
        self.stage_rename = _button("花签", self._rename)
        self.stage_empty = _button("腾盆", self._empty)
        for button in (self.stage_plant,self.stage_water,self.stage_rename,self.stage_empty):
            care.addWidget(button)
        sg.addLayout(care)
        tips = QHBoxLayout()
        tips.addWidget(_label("点花盆种花，点空位布置，邻座藏着故事。", prop="muted", wrap=True),1)
        self.ecology_caption = _label("", prop="chip")
        self.ecology_caption.setVisible(ecology_summary is not None)
        tips.addWidget(self.ecology_caption)
        self.stage_story_count = _label("", prop="chip")
        tips.addWidget(self.stage_story_count)
        sg.addLayout(tips)
        stage_actions = QHBoxLayout()
        stage_actions.addWidget(_button("请 Sundot 来玩", self._visit, primary=True))
        stage_actions.addStretch()
        self.workshop_button=_button("去花圃工坊 · 自由布置",self.show_workshop,primary=True)
        self.workshop_button.setVisible(WorkshopWidget is not None)
        stage_actions.addWidget(self.workshop_button)
        sg.addLayout(stage_actions)
        activity_row=QHBoxLayout()
        activity_row.addWidget(_label("庭院活动",prop="muted"))
        activity_row.addStretch()
        activity_row.addWidget(_button("逐光小径",lambda: self.on_launch_game("path")))
        self.stage_catch = _button("风中葵花籽",lambda: self.on_launch_game("catch"))
        self.stage_catch.hide()
        activity_row.addWidget(self.stage_catch)
        self.stage_bouquet = _button("花束工坊",lambda: self.on_launch_game("bouquet"))
        activity_row.addWidget(self.stage_bouquet)
        sg.addLayout(activity_row)

        scroll, _, g = _scroll()
        self._manage_tab=scroll
        self.tabs.addTab(scroll, "管理列表")
        self.tabs.setTabVisible(self.tabs.indexOf(scroll),False)
        tool_header=QHBoxLayout()
        tool_header.addWidget(_label("便捷管理 · 窗台花盆与摆件",prop="section"),1)
        tool_header.addWidget(_button("返回窗台",self._close_management))
        g.addLayout(tool_header)
        bar = QHBoxLayout()
        bar.addWidget(_label("四盆小花", prop="section"))
        bar.addStretch()
        self.flower_count = _label("", prop="chip")
        bar.addWidget(self.flower_count)
        g.addLayout(bar)

        pots = QHBoxLayout()
        pots.setSpacing(7)
        self.pot_tiles = [PotTile(i) for i in range(POTS)]
        for i, tile in enumerate(self.pot_tiles):
            pots.addWidget(tile, 1)
            tile.clicked.connect(lambda checked=False, idx=i: self._select(idx))
        g.addLayout(pots)

        tools = QHBoxLayout()
        tools.setSpacing(6)
        self.pot_hint = _label("", prop="muted")
        tools.addWidget(self.pot_hint, 1)
        self.plant_button = _button("选种子", self._seed_menu, primary=True)
        self.water_button = _button("浇水", self._water, primary=True)
        self.rename_button = _button("花签", self._rename)
        self.empty_button = _button("腾盆", self._empty)
        for action in (self.plant_button, self.water_button, self.rename_button, self.empty_button):
            tools.addWidget(action)
        g.addLayout(tools)

        bar2 = QHBoxLayout()
        bar2.addWidget(_label("摆件小径", prop="section"))
        bar2.addStretch()
        self.scene_status = _label("", prop="chip")
        bar2.addWidget(self.scene_status)
        g.addLayout(bar2)
        grid = QGridLayout()
        grid.setHorizontalSpacing(7)
        grid.setVerticalSpacing(5)
        self.decor_tiles = [DecorTile(i,self._art) for i in range(SLOTS)]
        for i, tile in enumerate(self.decor_tiles):
            grid.addWidget(tile, i//3, i%3)
            tile.clicked.connect(lambda checked=False, idx=i: self._decor_menu(idx))
        g.addLayout(grid)
        g.addWidget(_label("相邻摆件会发生小故事。也可以给风和阳光留个空位。", prop="muted", wrap=True))

        actions = QHBoxLayout()
        actions.addWidget(_button("请 Sundot 来玩", self._visit, primary=True))
        actions.addStretch()
        actions.addWidget(_button("逐光小径", lambda: self.on_launch_game("path")))
        self.catch_button = _button("风中葵花籽", lambda: self.on_launch_game("catch"))
        self.catch_button.hide()
        actions.addWidget(self.catch_button)
        self.bouquet_button = _button("花束工坊",lambda:self.on_launch_game("bouquet"))
        actions.addWidget(self.bouquet_button)
        g.addLayout(actions)
        g.addStretch()

        self.workshop = None
        if WorkshopWidget is not None:
            self.workshop = WorkshopWidget(self.state,self.on_reaction,on_manual_theme=self._manual_theme)
            self.tabs.addTab(self.workshop,"花圃工坊")

        diary_scroll, _, self.diary_layout = _scroll()
        self._journal_tab = diary_scroll
        self.tabs.addTab(diary_scroll, "秘密日记")
        album_scroll, _, self.album_layout = _scroll()
        self._album_tab = album_scroll
        self.tabs.addTab(album_scroll, "相册")
        coll_scroll, _, self.collection_layout = _scroll()
        self.tabs.addTab(coll_scroll, "图鉴收藏")

        note_frame = QFrame()
        self.note_frame = note_frame
        note_frame.setObjectName("GardenNote")
        note_row = QHBoxLayout(note_frame)
        note_row.setContentsMargins(8, 6, 10, 6)
        note_row.setSpacing(8)
        atlas = QPixmap(str(Path(__file__).resolve().parent / "assets" / "spritesheet-extended.png"))
        if not atlas.isNull() and atlas.width() >= 7*192 and atlas.height() >= 208:
            portrait = QLabel()
            portrait.setObjectName("GardenPortrait")
            portrait.setFixedSize(39, 39)
            portrait.setAlignment(Qt.AlignmentFlag.AlignCenter)
            portrait.setPixmap(atlas.copy(6*192, 18, 192, 171).scaled(
                36, 36, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            note_row.addWidget(portrait, 0, Qt.AlignmentFlag.AlignVCenter)
        lines = QVBoxLayout()
        lines.setSpacing(1)
        note_title = _label("SUNDOT · 庭院手记")
        note_title.setObjectName("NoteHeading")
        lines.addWidget(note_title)
        self.note = _label("先种一颗小太阳，或去小径给它找个邻居。", prop="paper", wrap=True)
        lines.addWidget(self.note)
        note_row.addLayout(lines, 1)
        root.addWidget(note_frame)

        self.clock = QTimer(self)
        self.clock.setInterval(500)
        self.clock.timeout.connect(self._update_care)
        self.clock.timeout.connect(self._refresh_environment)
        self.follow_environment.toggled.connect(self._visual_changed)
        self.animate_environment.toggled.connect(self._visual_changed)
        self._refresh_environment()
        self.tabs.currentChanged.connect(self._tab_changed)
        self.refresh()

    def set_environment(self, weather, now=None):
        # Supply a weather snapshot (now can override the clock for previews).
        self._weather=weather
        self._now_override=now
        self._refresh_environment()

    def _refresh_environment(self):
        env=environment(self._visual_prefs,self._weather,self._now_override)
        self.environment_caption.setText(env.caption())
        self.scene.set_environment(env)
        if self.workshop is not None:self.workshop.set_environment(env)

    def _visual_changed(self,*_):
        self._visual_prefs=VisualPreferences(self.follow_environment.isChecked(),
                                            self.animate_environment.isChecked())
        self._refresh_environment()
        if not self._visual_prefs.save(self._visual_settings_path):
            self.environment_caption.setToolTip("景观偏好暂未保存；当前会话仍有效。")
        else:
            self.environment_caption.setToolTip("虚拟景观，仅影响外观。")
        self.animate_environment.setEnabled(self._visual_prefs.follow)

    def _manual_theme(self):
        self.follow_environment.setChecked(False)

    def showEvent(self, event):
        super().showEvent(event)
        self._refresh_environment()
        self.refresh()
        self.clock.start()

    def hideEvent(self, event):
        self.clock.stop()
        super().hideEvent(event)

    def _tab_changed(self,index):
        self.note_frame.setVisible(self.tabs.currentWidget() is not self.workshop)
        if self.tabs.currentWidget() is not self._manage_tab and self.tabs.isTabVisible(self.tabs.indexOf(self._manage_tab)):
            self.tabs.setTabVisible(self.tabs.indexOf(self._manage_tab),False)
        self.refresh()

    def _open_management(self):
        self.tabs.setTabVisible(self.tabs.indexOf(self._manage_tab),True)
        self.tabs.setCurrentWidget(self._manage_tab)

    def _close_management(self):
        self.tabs.setCurrentWidget(self._scene_tab)
        self.tabs.setTabVisible(self.tabs.indexOf(self._manage_tab),False)

    def set_catch_available(self, available: bool):
        self.catch_button.setVisible(available)
        self.stage_catch.setVisible(available)

    def set_bouquet_available(self, available: bool):
        self.bouquet_button.setVisible(available)
        self.stage_bouquet.setVisible(available)

    def show_workshop(self):
        if self.workshop is not None:
            self.tabs.setCurrentWidget(self.workshop)
            self.show();self.raise_()

    def show_album(self):
        self.tabs.setCurrentWidget(self._album_tab)
        self.show()
        self.raise_()

    def show_journal(self):
        self.tabs.setCurrentWidget(self._journal_tab)
        self.show()
        self.raise_()

    def _select(self, index):
        self._selection = index
        for i, tile in enumerate(self.pot_tiles):
            tile.update_info(self.state.pots[i], i == index)
        self.scene.sync(self.state.pots,self.state.slots,index)
        self._update_care()

    def _update_care(self):
        if not hasattr(self, "pot_hint"):
            return
        index = self._selection
        pp = self.state.pots[index]
        for plant, rename, empty, water, hint in (
                (self.plant_button,self.rename_button,self.empty_button,self.water_button,self.pot_hint),
                (self.stage_plant,self.stage_rename,self.stage_empty,self.stage_water,self.stage_pot_hint)):
            plant.setVisible(pp is None)
            rename.setVisible(pp is not None)
            empty.setVisible(pp is not None)
            water.setVisible(pp is not None and pp["stage"] < 3)
            if pp is None:
                hint.setText(f"{index+1} 号盆 · 等一颗种子")
            elif pp["stage"] >= 3:
                hint.setText(f"{index+1} 号盆 · 盛开中")
            else:
                left = max(0, math.ceil(pp["ready_at"] - time.time()))
                hint.setText(f"{index+1} 号盆 · {'湿润' if left else '可以浇水'}")
                water.setEnabled(left == 0)
                water.setText(f"{left} 秒后可浇水" if left else "浇水")

    def _react(self, result):
        if result["text"]:
            self.note.setText(result["text"])
        if self.state.save_warning:
            self.note.setText(self.note.text() + "\n" + self.state.save_warning)
        self.on_reaction(result["animation"], result["text"])
        if self.tabs.currentWidget() is self._scene_tab:
            match = next((item for item in self.state.scenes() if item[3] == result["text"]),None)
            self.scene.play(result["animation"],match[0] if match else "",match[2] if match else "")
        self.refresh()

    def _seed_menu(self):
        index = self._selection
        menu = QMenu(self)
        menu.setTitle("选一颗种子")
        for key, flower in FLOWERS.items():
            if key in self.state.data["seeds"]:
                menu.addAction(f"播种 · {flower[0]}", lambda k=key, i=index: self._react(self.state.plant(i, k)))
        anchor = self.stage_plant if self.tabs.currentWidget() is self._scene_tab else self.plant_button
        try:
            menu.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))
        finally:
            if isValid(menu):
                menu.deleteLater()

    def _water(self):
        self._react(self.state.water(self._selection))

    def _rename(self):
        index = self._selection
        pp = self.state.pots[index]
        if not pp:
            return
        name, ok = QInputDialog.getText(self, "写花签", "小名（可留空，最多 16 个字）：", text=pp["name"])
        if ok:
            self._react(self.state.rename(index, name))

    def _empty(self):
        index = self._selection
        answer = QMessageBox.question(self, "给新种子留位置",
             "腾出这个花盆？种子仍可重新播种，图鉴里的开花记录不会丢失。",
             QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
             QMessageBox.StandardButton.No)
        if answer == QMessageBox.StandardButton.Yes:
            self._react(self.state.empty_pot(index))

    def _decor_menu(self, index, anchor=None):
        menu = QMenu(self)
        for key, item in DECOR.items():
            if key in self.state.data["decor"]:
                label = item[0] + ("（在别处，移到这里）" if key in self.state.slots and
                                   self.state.slots.index(key) != index else "")
                menu.addAction(label, lambda k=key, i=index: self._react(self.state.place_decor(i, k)))
        if self.state.slots[index]:
            menu.addSeparator()
            menu.addAction("收起摆件", lambda i=index: self._react(self.state.place_decor(i, None)))
        anchor = self.decor_tiles[index] if anchor is None else anchor
        try:
            menu.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))
        finally:
            if isValid(menu):
                menu.deleteLater()

    def _visit(self):
        self._react(self.state.visit_garden())

    @staticmethod
    def _clear(layout):
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()

    def _rebuild_diary(self):
        entries = self.state.data["journal"]
        sig = tuple(entries.items())
        if sig == self._journal_sign:
            return
        self._journal_sign = sig
        layout = self.diary_layout
        self._clear(layout)
        layout.addWidget(_label(f"夹在书页里 · {len(entries)} / {len(DIARY)}", prop="section"))
        layout.addWidget(_label("发现过的瞬间会留在这里。没遇到的，也有一点线索。", prop="muted", wrap=True))
        ordered = [*reversed(entries), *(k for k in DIARY if k not in entries)]
        for key in ordered:
            title, hint, body = DIARY[key]
            found = key in entries
            card = QFrame()
            card.setProperty("card", True)
            col = QVBoxLayout(card)
            col.setContentsMargins(11, 8, 11, 8)
            col.setSpacing(3)
            row = QHBoxLayout()
            row.addWidget(_label(title if found else f"未拆开的书签 · {list(DIARY).index(key)+1:02}", prop="section"))
            row.addStretch()
            row.addWidget(_label(entries[key] if found else "线索", prop="chip"))
            col.addLayout(row)
            col.addWidget(_label(body if found else hint, prop=None if found else "muted", wrap=True))
            layout.addWidget(card)
        layout.addStretch()

    def _collection_card(self, kind, name, body, status, seen):
        frame = QFrame()
        frame.setProperty("card", True)
        row = QHBoxLayout(frame)
        row.setContentsMargins(8, 7, 10, 7)
        row.setSpacing(7)
        art = QLabel()
        asset = QPixmap(44, 44)
        asset.fill(Qt.GlobalColor.transparent)
        p = QPainter(asset)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setOpacity(1 if seen else .42)
        if kind in FLOWERS:
            _line(p, 22, 34, 22, 17, "#7f9565", 1.9)
            _leaf(p, 21, 32, -154, .62, "#96ab76")
            _bloom(p, kind, 22, 17, 11)
        elif kind in DECOR:
            if kind in _model.SHOP_ONLY_DECOR:
                fitted(p,self._art.get(kind),QRectF(1,1,42,42),align_floor=False)
            else:
                p.scale(.9, .93)
                _decor(p, kind)
        else:
            _ellipse(p, 7, 7, 30, 30, "#e9cd82")
            _ellipse(p, 10, 10, 24, 24, "#f4df9f")
            _bloom(p, "sunflower", 22, 22, 9)
        p.end()
        art.setPixmap(asset)
        row.addWidget(art)
        words = QVBoxLayout()
        words.setSpacing(2)
        head = QHBoxLayout()
        head.addWidget(_label(name, prop="section"))
        head.addStretch()
        head.addWidget(_label(status, prop="chip"))
        words.addLayout(head)
        words.addWidget(_label(body, prop="muted", wrap=True))
        row.addLayout(words, 1)
        return frame

    def _rebuild_collection(self):
        d = self.state.data
        sig = tuple(tuple(d[k]) for k in ("seeds", "blooms", "decor", "badges"))
        if sig == self._catalog_sign:
            return
        self._catalog_sign = sig
        layout = self.collection_layout
        self._clear(layout)
        for label, total, have in (("花种", len(FLOWERS), len(d["seeds"])),
                                  ("摆件", len(DECOR), len(d["decor"])),
                                  ("纪念牌", len(BADGES), len(d["badges"]))):
            layout.addWidget(_label(f"{label} · {have} / {total}", prop="section"))
            if label == "花种":
                for key, (name, _, desc) in FLOWERS.items():
                    own = key in d["seeds"]
                    status = "开过花" if key in d["blooms"] else "可播种" if own else "未发现"
                    layout.addWidget(self._collection_card(key, name, desc, status, own))
            elif label == "摆件":
                for key, (name, _, desc, _, _) in DECOR.items():
                    own = key in d["decor"]
                    layout.addWidget(self._collection_card(key, name, desc, "已收藏" if own else "未发现", own))
            else:
                for key, (name, desc) in BADGES.items():
                    own = key in d["badges"]
                    layout.addWidget(self._collection_card(key, name, desc, "已获得" if own else "未获得", own))
        layout.addStretch()

    def _open_memory(self,key):
        item=getattr(_model,"MEMORIES",{}).get(key)
        entries=self.state.data.get("memories",{})
        if not item or key not in entries:
            return
        title,_hint,caption,asset_path=item
        dlg=QDialog(self)
        dlg.setObjectName("MemoryPhoto")
        dlg.setWindowTitle(f"Sundot · {title}")
        dlg.setStyleSheet(STYLE)
        dlg.resize(530,360)
        col=QVBoxLayout(dlg)
        col.setContentsMargins(12,12,12,12)
        headline=QHBoxLayout()
        headline.addWidget(_label(title,prop="section"),1)
        headline.addWidget(_label(entries[key],prop="chip"))
        col.addLayout(headline)
        art=MemoryArt(self._art,key,asset_path,True)
        art.setFixedHeight(275)
        art.setCursor(Qt.CursorShape.ArrowCursor)
        art.setToolTip("")
        col.addWidget(art)
        col.addWidget(_label(caption,wrap=True))
        col.addWidget(_button("收好照片",dlg.accept,primary=True))
        dlg.exec()

    def _rebuild_album(self):
        memory_catalog = getattr(_model,"MEMORIES",{})
        entries = self.state.data.get("memories",{})
        sig = tuple(entries.items()) + tuple(memory_catalog.keys())
        if sig == self._album_sign:
            return
        self._album_sign = sig
        layout=self.album_layout
        self._clear(layout)
        layout.addWidget(_label(f"晒在窗边的照片 · {len(entries)} / {len(memory_catalog)}",prop="section"))
        layout.addWidget(_label("真正发生过的日子才会显影。继续种花、散步和陪她玩，收进更多小小纪念。",prop="muted",wrap=True))
        grid_frame=QWidget()
        grid=QGridLayout(grid_frame)
        grid.setContentsMargins(0,0,0,0)
        grid.setHorizontalSpacing(9);grid.setVerticalSpacing(9)
        for i,(key,(title,hint,caption,asset_path)) in enumerate(memory_catalog.items()):
            found=key in entries
            card=QFrame();card.setProperty("card",True)
            col=QVBoxLayout(card);col.setContentsMargins(7,7,7,9);col.setSpacing(5)
            art=MemoryArt(self._art,key,asset_path,found)
            if found:
                art.clicked.connect(lambda checked=False,k=key:self._open_memory(k))
            col.addWidget(art)
            row=QHBoxLayout()
            title_label=_label(title if found else f"底片 {i+1:02}",prop="section",wrap=True)
            row.addWidget(title_label,1)
            row.addWidget(_label(entries[key] if found else "未显影",prop="chip"))
            col.addLayout(row)
            col.addWidget(_label(caption if found else hint,prop="muted",wrap=True))
            col.addStretch()
            grid.addWidget(card,i//2,i%2)
        grid.setColumnStretch(0,1);grid.setColumnStretch(1,1)
        layout.addWidget(grid_frame)
        layout.addStretch()

    def refresh(self):
        self._select(self._selection)
        for tile, key in zip(self.decor_tiles, self.state.slots):
            tile.update_prop(key)
        self.flower_count.setText(f"已种开 {len(self.state.data['blooms'])} / {len(FLOWERS)} 种")
        self.scene_status.setText(f"小故事 · {len(self.state.scenes())}")
        self.stage_flower_count.setText(f"已种开 {len(self.state.data['blooms'])} / {len(FLOWERS)} 种")
        self.stage_story_count.setText(f"小故事 · {len(self.state.scenes())}")
        if ecology_summary is not None:
            summary = ecology_summary(self.state.data)
            self.ecology_caption.setText(summary.get("caption",""))
            self.scene.set_ecology(summary)
        if self.workshop is not None and self.tabs.currentWidget() is self.workshop:
            self.workshop.refresh()
        self._rebuild_diary()
        self._rebuild_album()
        self._rebuild_collection()
