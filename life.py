"""Sundot's optional paper-and-sunlight everyday companion panel."""
from __future__ import annotations

import math
import time
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QRectF, QSize, Qt, QSignalBlocker, QTimer
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFrame, QHBoxLayout, QLabel, QProgressBar,
    QPushButton, QScrollArea, QSizePolicy, QTabWidget, QVBoxLayout, QWidget, QMessageBox,
)
from state import DECOR, FLOWERS, LIFE_FOODS, LIFE_ACTIVITIES, LIFE_WEARABLES, LIFE_DECOR_PRICES, SHOP_ONLY_DECOR, life_fullness_label

CREAM = "#fff9eb"
INK = "#59442b"
OLIVE = "#6a7751"
GOLD = "#bd8c40"
STYLE = """
QDialog#lifeWindow { background: #f4ead7; color: #59442b; }
QWidget#lifePage { background: #f4ead7; }
QFrame#lifeCard {
    background: #fff9ec; border: 1px solid #e3cfaa; border-radius: 12px;
}
QFrame#statusCard {
    background: #fffaf0; border: 1px solid #d9c29b; border-radius: 13px;
}
QLabel { color: #59442b; background: transparent; }
QLabel#heading { color: #535d40; font-weight: 600; font-size: 18px; }
QLabel#rowTitle { color: #4c5839; font-weight: 600; font-size: 15px; }
QLabel#muted { color: #826f52; font-size: 12px; }
QLabel#meta { color: #ad7834; font-weight: 600; font-size: 12px; }
QLabel#coin { color: #84591f; font-weight: 700; font-size: 18px; }
QLabel#receipt {
    background: #e9eddb; color: #4c5b3c;
    border: 1px solid #cfdbb6; border-radius: 9px; padding: 8px;
}
QLabel#receipt[ok="false"] {
    background: #f5e7d1; border: 1px solid #e2caa6; color: #8b5c2c;
}
QPushButton {
    color: #4f5e3c; background: #e7eddb; border: 1px solid #c7d2ad;
    border-radius: 8px; padding: 7px 12px; font-weight: 600; min-height: 19px;
}
QPushButton:hover { background: #d9e5c4; }
QPushButton:pressed { background: #cadab0; }
QPushButton:disabled {
    color: #a19887; background: #f0e6d5; border-color: #e0d5c0;
}
QPushButton[role="secondary"] {
    background: #f8edda; border-color: #ddc6a0; color: #835b2c;
}
QPushButton[role="secondary"]:hover { background: #f1dfbb; }
QPushButton[role="secondary"]:disabled { color: #a19887; background: #f0e6d5; }
QProgressBar {
    background: #f1e7d6; border: 1px solid #e1d2b3; border-radius: 7px;
    text-align: center; color: #5a4830; font-weight: 600; min-height: 13px; max-height: 16px;
}
QProgressBar::chunk { background: #98ad72; border-radius: 6px; margin: 1px; }
QProgressBar#activityProgress::chunk { background: #d5b16d; }
QTabWidget::pane {
    background: #f4ead7; border: 1px solid #dfcba7; border-radius: 10px; top: -1px;
}
QTabBar::tab {
    color: #79664a; background: #eadaBC; border: 1px solid #e1cdab;
    border-top-left-radius: 8px; border-top-right-radius: 8px;
    padding: 9px 14px; margin-right: 3px; font-weight: 600;
}
QTabBar::tab:selected { background: #fff9ec; color: #535f3d; border-color: #cfbc99; }
QTabBar::tab:hover:!selected { background: #f2e6d2; }
QScrollArea { border: 0; background: transparent; }
QScrollBar:vertical { background: #eadfc9; width: 11px; border-radius: 5px; margin: 6px 0 6px 0; }
QScrollBar::handle:vertical { min-height: 28px; background: #c2bc99; border-radius: 5px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QCheckBox { color: #4d593e; font-weight: 600; spacing: 8px; }
QComboBox {
    color: #4c593d; background: #fff4dc; border: 1px solid #dec9a4;
    border-radius: 7px; padding: 6px 10px; min-height: 22px;
}
QComboBox QAbstractItemView { background: #fff6e5; color: #59442b; selection-background-color: #dde7cd; }
"""


def _label(text: str = "", obj: str = "", *, wrap: bool = False) -> QLabel:
    label = QLabel(text)
    if obj:
        label.setObjectName(obj)
    label.setWordWrap(wrap)
    label.setTextFormat(Qt.TextFormat.PlainText)
    return label


def _button(text: str, callback: Callable, *, secondary: bool = False) -> QPushButton:
    button = QPushButton(text)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    if secondary:
        button.setProperty("role", "secondary")
    button.clicked.connect(callback)
    return button


def _card(name: str = "lifeCard") -> QFrame:
    card = QFrame()
    card.setObjectName(name)
    return card


def seconds_text(value: float) -> str:
    seconds = max(0, math.ceil(value))
    minutes, rest = divmod(seconds, 60)
    if minutes:
        return f"{minutes} 分 {rest:02d} 秒"
    return f"{rest} 秒"


def activity_brief(life: dict, now: float | None = None) -> str:
    job = life.get("activity")
    if not job:
        return "自由活动中"
    name = LIFE_ACTIVITIES.get(job.get("id"), ("日常小事",))[0]
    remaining = float(job.get("ends_at", 0)) - (time.time() if now is None else now)
    return f"{name} · {seconds_text(remaining) if remaining > 0 else '即将结算'}"


class _Hero(QWidget):
    """A quiet illustrated window banner; no remote image dependency."""
    def __init__(self, assets: Path):
        super().__init__()
        self.scene = QPixmap(str(assets / "garden_scene.png"))
        self.pet = QPixmap(str(assets / "sitting.png"))
        self.setMinimumHeight(132)
        self.setMaximumHeight(154)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName("Sundot 的生活小屋")

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        rect = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        path = QPainterPath()
        path.addRoundedRect(rect, 15, 15)
        p.fillPath(path, QColor("#f3e0bb"))
        p.setClipPath(path)
        w, h = self.width(), self.height()
        if not self.scene.isNull():
            scaled = self.scene.scaled(QSize(w, h), Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                       Qt.TransformationMode.SmoothTransformation)
            p.drawPixmap((w-scaled.width())//2, (h-scaled.height())//2, scaled)
        veil = QLinearGradient(0, 0, w, 0)
        veil.setColorAt(0, QColor(255, 248, 228, 253))
        veil.setColorAt(.48, QColor(255, 246, 218, 222))
        veil.setColorAt(.8, QColor(255, 245, 217, 48))
        veil.setColorAt(1, QColor(255, 245, 217, 10))
        p.fillRect(rect, veil)
        if not self.pet.isNull():
            pet = self.pet.scaled(QSize(128, h-12), Qt.AspectRatioMode.KeepAspectRatio,
                                  Qt.TransformationMode.SmoothTransformation)
            p.drawPixmap(w-pet.width()-26, h-pet.height()-5, pet)
        p.setPen(QColor("#6b7754"))
        font = QFont("Microsoft YaHei UI")
        font.setPixelSize(11)
        font.setBold(True)
        p.setFont(font)
        p.drawText(QRectF(24, 14, w-40, 22), Qt.AlignmentFlag.AlignLeft, "S U N D O T    /    小 小 日 常")
        font.setPixelSize(24)
        p.setFont(font)
        p.setPen(QColor("#4c593d"))
        p.drawText(QRectF(24, 39, w-37, 40), Qt.AlignmentFlag.AlignLeft, "生活小屋")
        font.setPixelSize(13)
        font.setBold(False)
        p.setFont(font)
        p.setPen(QColor("#775839"))
        p.drawText(QRectF(25, 83, max(100,w-170), 45),
                   Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap,
                   "小日子，慢慢过。\n不赶时间，也不用天天签到。")
        p.end()


class _Icon(QWidget):
    def __init__(self, assets: Path, key: str, fallback: str, alternate: str = ""):
        super().__init__()
        names = [assets/"life"/f"{key}.png", assets/"garden"/f"{alternate or key}.png"]
        self.image = QPixmap()
        for candidate in names:
            if candidate.is_file():
                self.image = QPixmap(str(candidate))
                if not self.image.isNull():
                    break
        self.fallback = fallback
        self.setFixedSize(64, 64)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setPen(QColor("#e5d4b2"))
        p.setBrush(QColor("#f7ecd6"))
        p.drawRoundedRect(QRectF(1,1,62,62),13,13)
        if not self.image.isNull():
            img = self.image.scaled(QSize(56,56), Qt.AspectRatioMode.KeepAspectRatio,
                                    Qt.TransformationMode.SmoothTransformation)
            p.drawPixmap((64-img.width())//2,(64-img.height())//2,img)
        else:
            font = QFont("Microsoft YaHei UI")
            font.setPixelSize(25)
            font.setBold(True)
            p.setFont(font)
            p.setPen(QColor("#b78b4e"))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.fallback)
        p.end()


class LifeWindow(QDialog):
    """Optional player UI: never opened by the ambient scheduler."""
    def __init__(self, state, assets: Path, on_action: Callable, on_setting: Callable,
                 *, daily_context=None, on_daily_action=None):
        super().__init__()
        self.state = state
        self.assets = Path(assets)
        self.on_action = on_action
        self.on_setting = on_setting
        self.daily_context = daily_context
        self.on_daily_action = on_daily_action
        self.food_rows = {}
        self.activity_rows = {}
        self.wear_rows = {}
        self.decor_rows = {}
        self._shop_art_ready={key:not QPixmap(str(self.assets/folder/(key+".png"))).isNull()
                              for folder,keys in (("life",("star_clip","daisy_bow")),
                                                  ("garden",SHOP_ONLY_DECOR)) for key in keys}
        self.controls = {}
        self.setObjectName("lifeWindow")
        self.setWindowTitle("Sundot · 生活小屋")
        self.setStyleSheet(STYLE)
        self.setFont(QFont("Microsoft YaHei UI", 10))
        self.setMinimumSize(505, 490)
        self.resize(655, 725)
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(9)
        root.addWidget(_Hero(self.assets))
        root.addWidget(self._make_status())

        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)
        self._make_food_page(self._new_page("餐桌 · 背包"))
        self._make_activity_page(self._new_page("今日安排"))
        self._make_shop_page(self._new_page("小铺 · 衣装"))
        self._make_settings_page(self._new_page("陪伴设置"))
        self.receipt = _label("把一份小心意留在今天。", "receipt", wrap=True)
        self.receipt.setProperty("ok", True)
        root.addWidget(self.receipt)
        self.save_note = _label("", "receipt", wrap=True)
        self.save_note.setProperty("ok", False)
        root.addWidget(self.save_note)
        self.clock = QTimer(self, interval=1000)
        self.clock.timeout.connect(self.refresh_clock)
        self.refresh()

    def _make_status(self) -> QFrame:
        card = _card("statusCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 9, 12, 9)
        layout.setSpacing(5)
        top = QHBoxLayout()
        self.coin_label = _label("20 枚零钱", "coin")
        self.stock_label = _label("餐桌 7 份", "muted")
        top.addWidget(self.coin_label)
        top.addStretch(1)
        top.addWidget(self.stock_label)
        layout.addLayout(top)
        row = QHBoxLayout()
        row.addWidget(_label("饱腹", "meta"))
        self.fullness = QProgressBar()
        self.fullness.setRange(0,100)
        self.fullness.setTextVisible(True)
        self.fullness.setFormat("%v / 100")
        row.addWidget(self.fullness, 1)
        self.fullness_text = _label("", "muted")
        row.addWidget(self.fullness_text)
        layout.addLayout(row)
        self.now_label = _label("自由活动中", "muted", wrap=True)
        layout.addWidget(self.now_label)
        return card

    def _new_page(self, title: str) -> QVBoxLayout:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        page = QWidget()
        page.setObjectName("lifePage")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(9, 9, 9, 10)
        layout.setSpacing(8)
        scroll.setWidget(page)
        self.tabs.addTab(scroll,title)
        return layout

    def _section(self, layout, title: str, body: str = ""):
        layout.addWidget(_label(title, "heading"))
        if body:
            layout.addWidget(_label(body, "muted", wrap=True))

    def _item(self, layout, key, glyph, name, body, alternate=""):
        card = _card()
        row = QHBoxLayout(card)
        row.setContentsMargins(9,8,9,8)
        row.setSpacing(9)
        row.addWidget(_Icon(self.assets, key, glyph, alternate))
        info = QVBoxLayout()
        info.setSpacing(3)
        info.addWidget(_label(name, "rowTitle", wrap=True))
        info.addWidget(_label(body, "muted", wrap=True))
        meta = _label("", "meta", wrap=True)
        info.addWidget(meta)
        row.addLayout(info,1)
        actions = QVBoxLayout()
        actions.setSpacing(5)
        row.addLayout(actions)
        layout.addWidget(card)
        return meta, actions

    def _make_food_page(self, layout):
        self._section(layout, "餐桌和零食篮", "她会自己从篮子里取食；饿时空篮会按饱腹和预算挑选一份点心。缺钱时闲下来会去小花店值班，不用担心饥饿惩罚。")
        icons = {"cookie":("饼",""),"seed":("籽","sunflower"),"cake":("糕","")}
        for key,(name,cost,fullness,desc) in LIFE_FOODS.items():
            mark, alternate = icons.get(key,("食",""))
            meta, buttons = self._item(layout,key,mark,name,desc,alternate)
            feed = _button("喂一份",lambda checked=False,k=key:self._act("feed_food",k))
            buy = _button(f"补 1 份 · {cost}",lambda checked=False,k=key:self._act("buy_food",k,1),secondary=True)
            many = _button(f"补 3 份 · {3*cost}",lambda checked=False,k=key:self._act("buy_food",k,3),secondary=True)
            buttons.addWidget(feed)
            restock = QHBoxLayout()
            restock.setSpacing(5)
            restock.addWidget(buy)
            restock.addWidget(many)
            buttons.addLayout(restock)
            self.food_rows[key] = (meta,feed,buy,many)
        layout.addStretch(1)

    def _make_activity_page(self, layout):
        self._section(layout,"今天想做什么？","给 Sundot 选一个虚拟日常小事。结束自动结算；切走或关闭软件也不用守着。")
        current = _card()
        v = QVBoxLayout(current)
        v.setContentsMargins(12,9,12,9)
        self.activity_status = _label("自由活动中","rowTitle",wrap=True)
        v.addWidget(self.activity_status)
        self.activity_progress = QProgressBar()
        self.activity_progress.setObjectName("activityProgress")
        self.activity_progress.setRange(0,100)
        self.activity_progress.setFormat("%p%")
        v.addWidget(self.activity_progress)
        self.cancel = _button("取消当前安排",lambda:self._act("cancel_activity"),secondary=True)
        v.addWidget(self.cancel)
        layout.addWidget(current)
        art = {"read":("书","book"), "garden":("花","sunflower"),
               "nap":("梦","bed"), "shop":("店","kettle")}
        for key,(name,duration,coins,_animation,desc) in LIFE_ACTIVITIES.items():
            glyph,alternate=art.get(key,("日",""))
            meta, buttons = self._item(layout,key,glyph,name,desc,alternate)
            start = _button("开始",lambda checked=False,k=key:self._act("begin_activity",k))
            buttons.addWidget(start)
            self.activity_rows[key]=(meta,start)
        layout.addStretch(1)

    def _make_shop_page(self, layout):
        self._section(layout,"窗边衣柜","零钱都是游戏内货币。喜爱的装扮可以收藏、穿戴或卸下。")
        marks = {"leaf_pin":"叶","amber_scarf":"暖","night_bow":"月","star_clip":"星","daisy_bow":"花"}
        for key,(name,price,desc) in LIFE_WEARABLES.items():
            meta, buttons = self._item(layout,key,marks.get(key,"饰"),name,desc)
            choose = _button("",lambda checked=False,k=key:self._choose_wearable(k))
            buttons.addWidget(choose)
            self.wear_rows[key]=(meta,choose)
        self.remove_wearable=_button("换回原来的样子",lambda:self._act("equip_wearable",None),secondary=True)
        layout.addWidget(self.remove_wearable)

        self._section(layout,"小小摆件铺","购买后会进入你的庭院收藏，可立即在庭院中摆放；部分旧摆件仍可通过原玩法解锁。")
        for key,price in LIFE_DECOR_PRICES.items():
            decoration=DECOR.get(key,(key,))
            name=decoration[0]
            note="仅小铺购买；可摆放、移动或收起，不改变花园生态或奖励。" if key in SHOP_ONLY_DECOR else f"也可免费获得：{decoration[2]}。"
            meta,buttons=self._item(layout,key,"物",name,note)
            buy=_button(f"带回家 · {price}",lambda checked=False,k=key:self._act("buy_decor",k),secondary=True)
            buttons.addWidget(buy)
            self.decor_rows[key]=(meta,buy)
        layout.addStretch(1)

    def _make_settings_page(self, layout):
        self._section(layout,"把节奏交给你","日常系统只观察自己的游戏状态，不监听电脑上的其他应用，也不会自动弹出窗口。")
        for key,title,desc in (
            ("life_auto","自主生活与自助补给","允许她自己取用、购买点心，缺钱时闲下来去小花店值班，并给出日常小提示。散步仍单独设置。"),
            ("life_routine","每日作息与生活习惯","按本地时间生成当天的柔和作息，只有空闲时才做生活小事。关闭后仍保留旧版日常、投食和游戏进度。"),
            ("life_bubbles","日常小气泡","关闭后不显示自动日常台词，主动摸头、投食仍有反馈。"),
            ("life_wander","短距离散步","允许空闲时小小移动，默认关闭，避免遮挡其他应用。"),
            ("life_desk_prop","桌角小花盆","在桌边摆一盆和庭院向日葵同步的装饰小花。不会增加或消耗库存；花开时她可能照看，允许散步时还会走过去。可以随时收起。"),
            ("life_visitors","庭院小访客","花圃里已经见过、环境依然适合的小访客会低频来到桌边。不消耗零钱，也不带来额外收益；安静、隐藏或安排活动时不来。"),
        ):
            card=_card()
            v=QVBoxLayout(card)
            v.setContentsMargins(12,10,12,10)
            box=QCheckBox(title)
            box.toggled.connect(lambda enabled,k=key:self._setting(k,enabled))
            v.addWidget(box)
            v.addWidget(_label(desc,"muted",wrap=True))
            layout.addWidget(card)
            self.controls[key]=box
        card=_card()
        v=QVBoxLayout(card);v.setContentsMargins(12,10,12,10)
        v.addWidget(_label("生活节奏","rowTitle"))
        self.frequency=QComboBox()
        for key,label in (("quiet","慢悠悠"),("normal","日常"),("lively","活泼一点")):
            self.frequency.addItem(label,key)
        self.frequency.currentIndexChanged.connect(self._frequency_changed)
        v.addWidget(self.frequency)
        v.addWidget(_label("只调节日常动作和气泡的间隔，不会增加签到任务或饱腹惩罚。","muted",wrap=True))
        layout.addWidget(card)
        card=_card()
        v=QVBoxLayout(card);v.setContentsMargins(12,10,12,10)
        v.addWidget(_label("闲时偏好","rowTitle"))
        self.preference=QComboBox()
        for key,label in (("natural","自然随机（默认）"),("read","更喜欢读绘本"),("garden","更喜欢看看花圃"),("nap","更喜欢小憩")):
            self.preference.addItem(label,key)
        self.preference.currentIndexChanged.connect(self._preference_changed)
        v.addWidget(self.preference)
        v.addWidget(_label("只轻轻改变她空闲时的姿态和小声话题，不会自动安排工作、消费库存或赚取零钱。","muted",wrap=True))
        layout.addWidget(card)
        if self.daily_context is not None:
            card=_card()
            v=QVBoxLayout(card);v.setContentsMargins(12,10,12,10)
            v.addWidget(_label("今天的小节奏","rowTitle"))
            self.daily_status=_label("","muted",wrap=True)
            self.daily_memory=_label("","muted",wrap=True)
            v.addWidget(self.daily_status)
            v.addWidget(_label("一点真实的生活记忆","rowTitle"))
            v.addWidget(self.daily_memory)
            if self.on_daily_action is not None:
                row=QHBoxLayout()
                reset=_button("重置习惯",lambda:self._daily_reset("reset_habits"),secondary=True)
                clear=_button("清除生活记忆",lambda:self._daily_reset("clear_memories"),secondary=True)
                row.addWidget(reset);row.addWidget(clear);v.addLayout(row)
            layout.addWidget(card)
        self._section(layout,"一直都可以休息","隐藏或关闭软件不消耗饱腹。就算零食篮空了，也不会饿死或生病；想陪她时再打开就好。")
        layout.addStretch(1)

    def _daily_reset(self, method: str):
        label="习惯偏好" if method=="reset_habits" else "生活记忆"
        if QMessageBox.question(self,"重置生活记录",
                f"清除这份{label}？不会清除庭院、小游戏或库存进度。") == QMessageBox.StandardButton.Yes:
            if self.on_daily_action(method) is False:
                QMessageBox.warning(self, "生活记录未改动",
                                    "本次清除未能保存，原有记录仍保留。请检查存档文件后再试。")
            self.refresh()

    def _refresh_daily(self):
        if not self.daily_context or not hasattr(self,"daily_status"):
            return
        data=self.daily_context()
        phases={"dawn":"晨间","morning":"上午","noon":"午间","afternoon":"下午",
                "dusk":"黄昏","evening":"晚间","night":"夜间"}
        labels={"read":"绘本","garden":"小花","play":"玩耍","groom":"整理","rest":"休息"}
        def clock(value):
            if not isinstance(value,(int,float)):
                return "随心"
            m=int(value)
            return ("次日" if m>=1440 else "")+f"{m%1440//60:02d}:{m%60:02d}"
        anchors=data.get("anchors",{})
        topics="、".join(labels.get(k,"日常") for k in data.get("interests",()))
        if self.state.settings.get("life_routine",True):
            self.daily_status.setText(
                f"{phases.get(data.get('phase'),'日常')} · 今天偏好 {topics or '随心日常'}\n"
                f"柔和作息：起床 {clock(anchors.get('wake'))}，午休 {clock(anchors.get('nap'))}，"
                f"夜晚安静 {clock(anchors.get('sleep'))}（不是必须完成的任务）")
        else:
            self.daily_status.setText("每日作息已关闭，保留旧版基础陪伴。")
        species={"bee":"蜜蜂","sparrow":"灰雀","butterfly":"蝴蝶","ladybug":"瓢虫","frog":"小蛙","moth":"月白飞蛾"}
        lines=[]
        for memory in data.get("memories",())[-4:]:
            k,val=memory.get("kind"),memory.get("value","")
            at=str(memory.get("at",""))[:10]
            if k=="visitor":
                label="桌边遇见"+species.get(val,"小访客")
            elif k=="flower":
                label="发现"+(FLOWERS[val][0] if val in FLOWERS else "小花")
            elif k=="pet":
                label={"pat":"被摸摸头","ears":"耳朵互动","tail":"尾巴互动","body":"戳了戳她","play":"戳了戳她"}.get(val,"一起陪伴")
            elif k=="play":
                label={"ball":"一起玩了毛线球","paper_butterfly":"一起玩了纸蝴蝶"}.get(val,"一起玩耍")
            elif k=="player":
                label="一起"+labels.get(val,"度过小日子")
            elif k=="bookmark":
                label="放下真实书签"
            else:
                label="完成了一件小事"
            lines.append(at+"  "+label)
        self.daily_memory.setText("\n".join(lines) if lines else "还没有真实的生活记忆，不着急，慢慢积累。")

    def _act(self, method: str, *args):
        result=self.on_action(method,*args)
        if isinstance(result,dict):
            self.receive_result(result)
        self.refresh()

    def _setting(self,key,value):
        self.on_setting(key,value)
        self.refresh()

    def _frequency_changed(self,index):
        value=self.frequency.itemData(index)
        if value is not None:
            self._setting("life_frequency",value)

    def _preference_changed(self,index):
        value=self.preference.itemData(index)
        if value is not None:
            self._setting("life_preference",value)

    def _choose_wearable(self,key):
        method="equip_wearable" if key in self.state.life["owned"] else "buy_wearable"
        self._act(method,key)

    def receive_result(self,result:dict):
        event=result.get("event")
        if event in {"ambient","activity_progress"}:
            return
        line=result.get("text","")
        if event == "life_save_failed" and not line:
            line = f"本次操作没有生效。{self.state.save_warning}"
        if not line:
            line={"activity_complete":"小事已经完成，零钱和记录已结算。",
                  "auto_eat":"Sundot 已经自己吃了一份零食。"}.get(event,"")
        if not line:
            return
        self.receipt.setText(line)
        self.receipt.setProperty("ok",bool(result.get("ok",True)))
        self.receipt.style().unpolish(self.receipt)
        self.receipt.style().polish(self.receipt)

    def show_tab(self,index:int):
        self.tabs.setCurrentIndex(index)

    def refresh_clock(self):
        job=self.state.life.get("activity")
        self.now_label.setText(activity_brief(self.state.life))
        self.activity_status.setText(activity_brief(self.state.life))
        if job:
            start,end=float(job["started_at"]),float(job["ends_at"])
            p=min(100,max(0,int((time.time()-start)/max(1,end-start)*100)))
            self.activity_progress.setFormat("%p%")
            self.activity_progress.setValue(p)
        else:
            self.activity_progress.setFormat("暂无安排")
            self.activity_progress.setValue(0)

    def refresh(self):
        life=self.state.life
        warning = self.state.save_warning
        self.save_note.setText(warning)
        self.save_note.setVisible(bool(warning))
        coins=life["coins"]
        self.coin_label.setText(f"{coins} 枚零钱")
        self.stock_label.setText(f"零食篮 · {sum(life['foods'].values())} 份")
        fullness=life["fullness"]
        self.fullness.setValue(round(fullness))
        self.fullness_text.setText(life_fullness_label(fullness))
        self.refresh_clock()
        for key,(meta,feed,buy,many) in self.food_rows.items():
            _,price,gain,_=LIFE_FOODS[key]
            count=life["foods"][key]
            meta.setText(f"库存 {count} 份 · 饱腹 +{gain}")
            feed.setText("喂一份" if count else "缺货")
            feed.setEnabled(count>0)
            buy.setEnabled(coins>=price and count<99)
            many.setEnabled(coins>=price*3 and count<=96)
        for key,(meta,start) in self.activity_rows.items():
            _,duration,coins_award,*_=LIFE_ACTIVITIES[key]
            completed=life["completed"].get(key,0)
            meta.setText(f"{seconds_text(duration)} · {'休息' if coins_award==0 else f'+{coins_award} 零钱'} · 完成 {completed} 次")
            current=life.get("activity")
            is_current=current is not None and current["id"]==key
            start.setText("进行中" if is_current else "开始")
            start.setEnabled(current is None)
        self.cancel.setEnabled(life.get("activity") is not None)
        for key,(meta,choose) in self.wear_rows.items():
            _,price,_=LIFE_WEARABLES[key]
            owned=key in life["owned"]
            equipped=key==life["equipped"]
            meta.setText("正在穿戴" if equipped else "已收藏" if owned else f"{price} 枚零钱")
            choose.setText("已穿戴" if equipped else "穿戴" if owned else f"购买并穿戴 · {price}")
            ready=self._shop_art_ready.get(key,True)
            choose.setEnabled(ready and not equipped and (owned or coins>=price))
            if not ready:
                choose.setText("美术资源缺失")
        self.remove_wearable.setEnabled(life["equipped"] is not None)
        for key,(meta,buy) in self.decor_rows.items():
            price=LIFE_DECOR_PRICES[key]
            owned=key in self.state.data["decor"]
            meta.setText("已在庭院收藏" if owned else f"{price} 枚零钱")
            buy.setText("已收藏" if owned else f"带回家 · {price}")
            ready=self._shop_art_ready.get(key,True)
            buy.setEnabled(ready and not owned and coins>=price)
            if not ready:
                buy.setText("美术资源缺失")
        for key,box in self.controls.items():
            with QSignalBlocker(box):
                box.setChecked(bool(self.state.settings.get(key,key not in ("life_wander","life_desk_prop"))))
        with QSignalBlocker(self.frequency):
            self.frequency.setCurrentIndex(max(0,self.frequency.findData(self.state.settings.get("life_frequency","normal"))))
        with QSignalBlocker(self.preference):
            self.preference.setCurrentIndex(max(0,self.preference.findData(self.state.settings.get("life_preference","natural"))))
        self._refresh_daily()

    def showEvent(self,event):
        self.refresh()
        self.clock.start()
        super().showEvent(event)

    def hideEvent(self,event):
        self.clock.stop()
        super().hideEvent(event)
