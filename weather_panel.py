"""Opt-in weather settings, deliberately separate from game state."""
from __future__ import annotations

from datetime import datetime
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QPushButton, QVBoxLayout)
from weather_service import WeatherController, WeatherView, KIND_LABELS, ATTRIBUTION

_STYLE = """
QDialog#weatherPanel { background:#f4ead7; color:#59442b; }
QLabel { color:#59442b; background:transparent; }
QLabel#weatherTitle { font-size:18px; font-weight:600; color:#53603d; }
QLabel#weatherMeta { font-size:12px; color:#826f52; }
QFrame#weatherCard { background:#fff9ec; border:1px solid #e3cfaa; border-radius:12px; }
QPushButton { background:#e7eddb; color:#4f5e3c; border:1px solid #c7d2ad; border-radius:8px; padding:8px 10px; font-weight:600; }
QPushButton:hover { background:#d9e5c4; }
QPushButton:disabled { background:#f0e6d5; color:#a19887; border-color:#decfb7; }
QPushButton[role="secondary"] { background:#f8edda; border-color:#ddc6a0; color:#835b2c; }
QPushButton[role="secondary"]:disabled { color:#a19887; background:#f0e6d5; }
QLineEdit, QListWidget { background:#fffaf0; color:#59442b; border:1px solid #ddc6a0; border-radius:8px; padding:6px; }
QListWidget::item { padding:6px; }
QListWidget::item:selected { background:#dde7cd; color:#465333; }
"""

def _label(text="", *, obj="", wrap=False, parent=None):
    label = QLabel(text, parent)
    if obj:
        label.setObjectName(obj)
    label.setWordWrap(wrap)
    label.setTextFormat(Qt.TextFormat.PlainText)
    return label

def _button(text, target, *, secondary=False, parent=None):
    button = QPushButton(text, parent)
    if secondary:
        button.setProperty("role", "secondary")
    button.clicked.connect(target)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    return button

def _time_text(stamp: float | None) -> str:
    if stamp is None:
        return "--"
    try:
        return datetime.fromtimestamp(stamp).strftime("%m-%d %H:%M")
    except (ValueError, OSError, OverflowError):
        return "--"

class WeatherPanel(QDialog):
    """Modeless reusable dialog. No network simply by opening the panel."""

    def __init__(self, controller: WeatherController, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.setObjectName("weatherPanel")
        self.setWindowTitle("Sundot · 天气景观")
        self.setModal(False)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self.setStyleSheet(_STYLE)
        self.resize(460, 540)

        layout = QVBoxLayout(self)
        layout.setSpacing(9)
        layout.setContentsMargins(15, 13, 15, 13)
        layout.addWidget(_label("今日小天气", obj="weatherTitle"))
        layout.addWidget(_label(
            "可选联网。只会将您亲自输入的城市名与选定城市的粗略坐标发送给 Open-Meteo；"
            "不获取设备位置。天气仅影响小人的动作与庭院景观，不改变游戏资源或生态。",
            obj="weatherMeta", wrap=True))

        card = QFrame()
        card.setObjectName("weatherCard")
        info = QVBoxLayout(card)
        info.setContentsMargins(10, 9, 10, 9)
        self.summary = _label("", obj="weatherTitle", wrap=True)
        self.detail = _label("", wrap=True)
        self.status_label = _label(controller.status, obj="weatherMeta", wrap=True)
        info.addWidget(self.summary)
        info.addWidget(self.detail)
        info.addWidget(self.status_label)
        action = QHBoxLayout()
        self.refresh_button = _button("手动更新", controller.refresh)
        self.resume_button = _button("恢复上次城市", controller.resume_last_city)
        self.disable_button = _button("关闭天气", lambda: controller.disable(), secondary=True)
        self.clear_button = _button("清除已选城市", lambda: controller.disable(clear_city=True), secondary=True)
        for widget in (self.refresh_button, self.resume_button, self.disable_button, self.clear_button):
            action.addWidget(widget)
        info.addLayout(action)
        layout.addWidget(card)

        layout.addWidget(_label("选择城市（首次使用或更改）", obj="weatherTitle"))
        bar = QHBoxLayout()
        self.query = QLineEdit()
        self.query.setPlaceholderText("城市名，可附加国家/地区")
        self.query.setMaxLength(80)
        self.query.returnPressed.connect(self._search)
        self.search_button = _button("查询候选（联网）", self._search)
        bar.addWidget(self.query, 1)
        bar.addWidget(self.search_button)
        layout.addLayout(bar)
        self.candidate_list = QListWidget()
        self.candidate_list.setMinimumHeight(100)
        self.candidate_list.currentItemChanged.connect(lambda *_: self._update_buttons())
        layout.addWidget(self.candidate_list, 1)
        self.search_status_label = _label("先查询候选，再选择并确认开启。", obj="weatherMeta", wrap=True)
        layout.addWidget(self.search_status_label)
        self.use_button = _button("使用选中城市并开启天气", self._use_selected)
        layout.addWidget(self.use_button)
        footer = QLabel(ATTRIBUTION)
        footer.setWordWrap(True)
        footer.setObjectName("weatherMeta")
        # External navigation is an explicit user click only.
        footer.setOpenExternalLinks(True)
        footer.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse | Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
        layout.addWidget(footer)
        layout.addWidget(_label("时况为气象模型估计值，并非室内温度或雷声实测；网络服务可能记录连接 IP。"
                                "安静/隐藏状态暂停自动联网，仍可手动查询；离线不影响正常游戏。",
                                obj="weatherMeta", wrap=True))

        controller.changed.connect(self._render)
        controller.status_changed.connect(self._update_status)
        controller.search_results.connect(self._set_candidates)
        controller.search_status.connect(self.search_status_label.setText)
        controller.busy_changed.connect(self._update_buttons)
        self._set_candidates(controller.candidates)
        self._render(controller.view())

    def _search(self):
        self.controller.search(self.query.text())

    def _use_selected(self):
        item = self.candidate_list.currentItem()
        if item is not None:
            cid = item.data(Qt.ItemDataRole.UserRole)
            if cid is not None:
                self.controller.select_city(cid)
                self._render(self.controller.view())

    def _set_candidates(self, cities):
        self.candidate_list.clear()
        for city in cities:
            item = QListWidgetItem(city.label)
            item.setData(Qt.ItemDataRole.UserRole, city.id)
            self.candidate_list.addItem(item)
        # Do not automatically select the first city: user's choice is explicit.
        self.candidate_list.setCurrentRow(-1)
        self._update_buttons()

    def _update_status(self, text: str):
        self.status_label.setText(text)
        self._render(self.controller.view())

    def _update_buttons(self):
        c = self.controller
        ready = not c.closed
        self.search_button.setEnabled(ready and not c.searching)
        self.query.setEnabled(ready and not c.searching)
        self.use_button.setEnabled(ready and not c.searching and self.candidate_list.currentItem() is not None)
        self.refresh_button.setEnabled(ready and c.enabled and not c.fetching)
        self.resume_button.setVisible(not c.enabled and c.city is not None)
        self.resume_button.setEnabled(ready and c.city is not None and not c.enabled)
        self.disable_button.setVisible(c.enabled)
        self.clear_button.setVisible(c.city is not None)

    def _render(self, view: WeatherView):
        c = self.controller
        if not c.enabled:
            self.summary.setText("天气同步未启用")
            self.detail.setText(f"上次选择：{view.city_label}" if view.city_label else "当前使用普通庭院作息。")
        elif view.freshness == "unknown":
            self.summary.setText(view.city_label or "已启用")
            self.detail.setText("暂无可用时况，使用普通作息。")
        else:
            quality = "当前时况（模型数据）" if view.freshness == "fresh" else "上次时况（已过期，仅供参考）"
            strength = {"light": "小", "moderate": "中", "heavy": "强"}.get(view.intensity, "")
            sky = KIND_LABELS.get(view.kind, "未知")
            if view.kind == "drizzle" and strength == "小":
                strength = ""
            self.summary.setText(f"{view.city_label}  ·  {strength}{sky}")
            self.detail.setText(f"{quality}；{view.temperature_c:.1f}°C  ·  风速 {view.wind_kmh:.1f} km/h\n"
                                f"时况时间（本机显示）：{_time_text(view.observed_at)}；更新：{_time_text(view.fetched_at)}")
        self._update_buttons()

    def showEvent(self, event):
        super().showEvent(event)
        self._render(self.controller.view())

    def closeEvent(self, event):
        # Search is foreground-only; authorized city synchronization can
        # continue even if the settings panel itself is closed.
        if self.controller.searching:
            self.controller.cancel_search()
            self.search_status_label.setText("城市查询已取消。")
        super().closeEvent(event)
