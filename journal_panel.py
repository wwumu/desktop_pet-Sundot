"""Low-cost on-demand desktop pet diary: one civil date, up to five entries."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFrame, QHBoxLayout,
                               QLabel, QMessageBox, QPushButton, QScrollArea, QVBoxLayout, QWidget)

_STYLE = """
QDialog { background: #f7f2e8; color: #504e3c; }
QWidget { color: #504e3c; font-family:'Microsoft YaHei UI','Segoe UI'; font-size:13px; }
QLabel#title { font-size:25px; font-weight:bold; color:#647747; }
QLabel#subtitle { color:#726e5f; }
QLabel#date { color:#7e6e48; font-size:17px; font-weight:bold; }
QLabel#diary { color:#504a38; font-size:15px; }
QScrollArea#pageScroll { border:none; background:#fffcf4; }
QWidget#pageContent { background:#fffcf4; }
QPushButton#details { background:#f6efdd; color:#736849; }
QLabel#entry { color:#514d38; padding:8px 10px; background:#fffdf5; border:1px solid #e5d9bc; border-radius:8px; }
QLabel#status { color:#986c46; }
QFrame#paper { background:#fffcf4; border:1px solid #d8c9a7; border-radius:12px; }
QComboBox { background:#fffdf7; border:1px solid #d5c8a8; border-radius:7px; padding:5px; }
QPushButton { background:#eee4ce; border:1px solid #cabd97; border-radius:7px; padding:6px 10px; }
QPushButton:hover { background:#e3e6ce; }
QPushButton#primary { background:#8c9e59; color:#fffdee; font-weight:bold; }
QPushButton#danger { color:#95614d; }
QPushButton:disabled { background:#e9e4d8; color:#aaa397; }
"""


class JournalPanel(QDialog):
    """Display only one date; no network, timers, transcript or extra game state."""
    def __init__(self, journal, parent=None):
        super().__init__(parent)
        self.journal = journal
        self.setWindowTitle("Sundot · 生活日记")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setStyleSheet(_STYLE)
        self.resize(520, 570)
        self.setMinimumSize(380, 430)
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(9)

        title = QLabel("Sundot 的生活日记")
        title.setObjectName("title")
        root.addWidget(title)
        subtitle = QLabel("只记真实完成的小事。日记留在本机，不会上传给聊天模型。")
        subtitle.setObjectName("subtitle")
        subtitle.setWordWrap(True)
        root.addWidget(subtitle)

        controls = QHBoxLayout()
        self.enabled_check = QCheckBox("记录每天生活")
        self.enabled_check.setToolTip("暂停后不再记录新事件；已有日记仍可回看。")
        controls.addWidget(self.enabled_check)
        controls.addStretch(1)
        self.refresh_button = QPushButton("刷新")
        controls.addWidget(self.refresh_button)
        root.addLayout(controls)

        dates = QHBoxLayout()
        self.previous_button = QPushButton("更早一页")
        self.date_box = QComboBox()
        self.next_button = QPushButton("更新一页")
        dates.addWidget(self.previous_button)
        dates.addWidget(self.date_box, 1)
        dates.addWidget(self.next_button)
        root.addLayout(dates)

        paper = QFrame()
        paper.setObjectName("paper")
        paper_layout = QVBoxLayout(paper)
        paper_layout.setContentsMargins(12, 12, 12, 12)
        self.page_scroll = QScrollArea()
        self.page_scroll.setObjectName("pageScroll")
        self.page_scroll.setWidgetResizable(True)
        self.page_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("pageContent")
        sheet = QVBoxLayout(content)
        sheet.setContentsMargins(4, 6, 4, 6)
        sheet.setSpacing(9)
        self.date_label = QLabel()
        self.date_label.setObjectName("date")
        sheet.addWidget(self.date_label)
        self.diary_label = QLabel()
        self.diary_label.setObjectName("diary")
        self.diary_label.setTextFormat(Qt.TextFormat.PlainText)
        self.diary_label.setWordWrap(True)
        self.diary_label.setOpenExternalLinks(False)
        self.diary_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        sheet.addWidget(self.diary_label)
        self.detail_button = QPushButton("展开当天记录")
        self.detail_button.setObjectName("details")
        self.detail_button.setCheckable(True)
        sheet.addWidget(self.detail_button)
        self.entry_labels = []
        for _ in range(5):
            label = QLabel()
            label.setObjectName("entry")
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            label.setMinimumHeight(40)
            self.entry_labels.append(label)
            sheet.addWidget(label)
            label.hide()
        self.empty_label = QLabel()
        self.empty_label.setObjectName("subtitle")
        self.empty_label.setWordWrap(True)
        sheet.addWidget(self.empty_label)
        sheet.addStretch(1)
        self.page_scroll.setWidget(content)
        paper_layout.addWidget(self.page_scroll)
        root.addWidget(paper, 1)

        self.status_label = QLabel()
        self.status_label.setObjectName("status")
        self.status_label.setTextFormat(Qt.TextFormat.PlainText)
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)
        note = QLabel("最多保留近 60 天，每页记 5 件小事。删除日记不影响游戏进度、道具或聊天记忆。")
        note.setObjectName("subtitle")
        note.setWordWrap(True)
        root.addWidget(note)
        footer = QHBoxLayout()
        self.delete_button = QPushButton("删除此页")
        self.clear_button = QPushButton("清空日记")
        self.clear_button.setObjectName("danger")
        self.close_button = QPushButton("收起")
        self.close_button.setObjectName("primary")
        footer.addWidget(self.delete_button)
        footer.addWidget(self.clear_button)
        footer.addStretch(1)
        footer.addWidget(self.close_button)
        root.addLayout(footer)
        self.enabled_check.toggled.connect(self._toggle)
        self.refresh_button.clicked.connect(self.refresh)
        self.date_box.currentIndexChanged.connect(self._display)
        self.detail_button.toggled.connect(self._display)
        self.previous_button.clicked.connect(lambda: self._move(1))
        self.next_button.clicked.connect(lambda: self._move(-1))
        self.delete_button.clicked.connect(self._delete_page)
        self.clear_button.clicked.connect(self._clear)
        self.close_button.clicked.connect(self.hide)
        self.refresh()

    def showEvent(self, event):
        self.refresh()
        super().showEvent(event)

    def refresh(self):
        selected = self.date_box.currentData()
        today = self.journal.today()
        dates = self.journal.dates()
        choices = sorted(set(dates + (today,)), reverse=True)
        self.date_box.blockSignals(True)
        self.date_box.clear()
        for day in choices:
            self.date_box.addItem(f"{day} · 今天" if day == today else day, day)
        preferred = selected if selected in choices else today
        self.date_box.setCurrentIndex(self.date_box.findData(preferred))
        self.date_box.blockSignals(False)
        self.enabled_check.blockSignals(True)
        self.enabled_check.setChecked(self.journal.enabled)
        self.enabled_check.blockSignals(False)
        self.enabled_check.setEnabled(not bool(self.journal.load_error))
        self.status_label.setText(self.journal.last_error or self.journal.load_error or
                                  ("记录已开启。" if self.journal.enabled else "记录已暂停，已有日记仍保留。"))
        self.clear_button.setEnabled(bool(self.journal.has_records or self.journal.load_error))
        self._display()

    def _display(self, *_):
        day = self.date_box.currentData()
        rows = self.journal.page(day) if isinstance(day, str) else ()
        self.date_label.setText(f"{day}  ·  {len(rows)} 件小事" if day else "今天")
        self.diary_label.setText(self.journal.diary(day) if rows else "")
        self.diary_label.setVisible(bool(rows))
        self.detail_button.setVisible(bool(rows))
        if not rows:
            self.detail_button.blockSignals(True)
            self.detail_button.setChecked(False)
            self.detail_button.blockSignals(False)
        expanded = self.detail_button.isChecked() and bool(rows)
        self.detail_button.setText("收起当天记录" if expanded else f"展开当天记录（{len(rows)} 件）")
        for i, label in enumerate(self.entry_labels):
            if i < len(rows):
                label.setText(f"{i+1:02d}.  {rows[i].text()}")
                label.setVisible(expanded)
            else:
                label.clear()
                label.hide()
        self.empty_label.setText("这一天没有留下小事。真实的活动完成后，才会添上新的记录。"
                                 if self.journal.enabled else "这一天没有日记。当前记录已暂停。")
        self.empty_label.setVisible(not rows)
        idx = self.date_box.currentIndex()
        self.previous_button.setEnabled(0 <= idx < self.date_box.count()-1)
        self.next_button.setEnabled(idx > 0)
        self.delete_button.setEnabled(bool(rows) and not self.journal.load_error)

    def _move(self, step):
        idx = self.date_box.currentIndex() + step
        if 0 <= idx < self.date_box.count():
            self.date_box.setCurrentIndex(idx)

    def _toggle(self, enabled):
        self.journal.set_enabled(enabled)
        self.refresh()

    def _confirm(self, title, message):
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(message)
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        return box.exec() == QMessageBox.StandardButton.Yes

    def _delete_page(self):
        day = self.date_box.currentData()
        if self.journal.page(day) and self._confirm("删除这一页？", f"永久清除 {day} 的日记内容，不改变游戏进度。"):
            self.journal.delete_page(day)
            self.refresh()

    def _clear(self):
        message = "永久清除所有本地日记页面，不影响游戏进度与聊天记忆。少量无原文的去重指纹会防止旧事件重复出现。"
        if self.journal.load_error:
            message = "当前日记档案无法读取。若继续，将用暂停状态的空白日记替换原文件，不影响游戏进度与聊天记忆。"
        if self._confirm("清空全部日记？", message):
            self.journal.clear_all()
            self.refresh()
