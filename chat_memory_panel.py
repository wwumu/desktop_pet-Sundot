"""Local-only memory/growth settings. No API calls and no background tasks."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QPushButton, QVBoxLayout)

from chat_memory import MEMORY_CATEGORIES, MemoryError as ChatMemoryError


class MemoryPanel(QDialog):
    def __init__(self, memory, parent=None, *, style="", share_memory=False, share_growth=False, forbidden_secret="",
                 allow_session=False, connected=False):
        super().__init__(parent)
        self.memory = memory
        self._forbidden_secret = forbidden_secret
        self._connected = connected
        self.setWindowTitle("Sundot · 记忆与成长")
        self.setStyleSheet(style + """
QListWidget { background: #fffdf8; border: 1px solid #d5c8a8; border-radius: 7px; padding: 4px; }
QListWidget::item:selected { background: #dce5c5; color: #3f4433; }
QPushButton#danger { color: #8c4f3b; }
""")
        self.resize(530, 540)
        layout = QVBoxLayout(self)
        self.enable_memory = QCheckBox("启用本地长期记忆（默认关闭）")
        self.share_memory = QCheckBox("随主动聊天分享相关记忆 · 发送前展示并确认")
        layout.addWidget(self.enable_memory)
        layout.addWidget(self.share_memory)
        note = QLabel("只记住你确认的非敏感喜好、话题和共同梗，不保存聊天原文。关闭不删除既有记录；可单独删除或清空。")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.items = QListWidget()
        layout.addWidget(self.items, 1)
        entry_row = QHBoxLayout()
        self.category = QComboBox()
        for key, label in MEMORY_CATEGORIES.items():
            self.category.addItem(label, key)
        self.text = QLineEdit()
        self.text.setMaxLength(180)
        self.text.setPlaceholderText("例如：喜欢向日葵和读小说")
        entry_row.addWidget(self.category)
        entry_row.addWidget(self.text, 1)
        layout.addLayout(entry_row)
        buttons = QHBoxLayout()
        self.add_btn = QPushButton("新增")
        self.edit_btn = QPushButton("保存修改")
        self.delete_btn = QPushButton("删除选中")
        self.clear_btn = QPushButton("清空记忆")
        for button in (self.add_btn, self.edit_btn, self.delete_btn, self.clear_btn):
            buttons.addWidget(button)
        layout.addLayout(buttons)
        self.enable_growth = QCheckBox("启用渐进的聊天风格成长（默认关闭）")
        self.share_growth = QCheckBox("允许随主动聊天分享有限成长特征 · 发送前确认")
        layout.addWidget(self.enable_growth)
        layout.addWidget(self.share_growth)
        self.allow_session = QCheckBox("本次连接允许直接分享已勾选背景（仍可预览）")
        self.allow_session.setToolTip("默认逐次确认。主动启用后在当前连接内不弹确认；清空、停用或退出后恢复逐次确认。")
        layout.addWidget(self.allow_session)
        self.profile = QLabel()
        self.profile.setWordWrap(True)
        layout.addWidget(self.profile)
        note2 = QLabel("成长只依据成功的实际对话，缓慢调整有限风格；不改写核心 Sundot 人设，不额外调用模型。")
        note2.setWordWrap(True)
        layout.addWidget(note2)
        growth_row = QHBoxLayout()
        self.audit_btn = QPushButton("查看成长记录")
        self.undo_btn = QPushButton("回退最近成长")
        self.reset_btn = QPushButton("恢复初始风格")
        self.close_btn = QPushButton("完成")
        self.close_btn.setObjectName("primary")
        for button in (self.audit_btn, self.undo_btn, self.reset_btn, self.close_btn):
            growth_row.addWidget(button)
        layout.addLayout(growth_row)
        self.purge_btn = QPushButton("清除全部本地记忆和成长")
        self.purge_btn.setObjectName("danger")
        layout.addWidget(self.purge_btn)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.enable_memory.setChecked(memory.enabled)
        self.enable_growth.setChecked(memory.growth_enabled)
        self.share_memory.setChecked(share_memory and memory.enabled)
        self.share_growth.setChecked(share_growth and memory.growth_enabled)
        self.allow_session.setChecked(allow_session and connected)
        self.share_memory.toggled.connect(self._session_control)
        self.share_growth.toggled.connect(self._session_control)
        self.enable_memory.toggled.connect(self._set_memory)
        self.enable_growth.toggled.connect(self._set_growth)
        self.items.currentItemChanged.connect(self._selected)
        self.add_btn.clicked.connect(self._add)
        self.edit_btn.clicked.connect(self._edit)
        self.delete_btn.clicked.connect(self._delete)
        self.clear_btn.clicked.connect(self._clear)
        self.audit_btn.clicked.connect(self._audit)
        self.purge_btn.clicked.connect(self._purge)
        self.undo_btn.clicked.connect(self._undo)
        self.reset_btn.clicked.connect(self._reset)
        self.close_btn.clicked.connect(self.accept)
        self._refresh()

    def _message(self, value):
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setText(value)

    def _call(self, callback, *args):
        try:
            result = callback(*args)
            self._message("没有新的变化。" if result is False else "已更新本地设置。")
        except ChatMemoryError as err:
            self._message(str(err))
        except OSError:
            self._message("本地记忆文件无法保存，未确认更新。")
        self._refresh()

    def _session_control(self):
        available = self._connected and (self.share_memory.isChecked() or self.share_growth.isChecked())
        self.allow_session.setEnabled(available)
        if not available:
            self.allow_session.setChecked(False)

    def _refresh(self):
        for checkbox, enabled in ((self.enable_memory, self.memory.enabled),
                                  (self.enable_growth, self.memory.growth_enabled)):
            checkbox.blockSignals(True)
            checkbox.setChecked(enabled)
            checkbox.blockSignals(False)
        self.share_memory.setEnabled(self.memory.enabled)
        self.share_growth.setEnabled(self.memory.growth_enabled)
        if not self.memory.enabled:
            self.share_memory.setChecked(False)
        if not self.memory.growth_enabled:
            self.share_growth.setChecked(False)
        self._session_control()
        self.items.blockSignals(True)
        self.items.clear()
        if self.memory.enabled:
            try:
                for entry in self.memory.entries():
                    item = QListWidgetItem(f"{MEMORY_CATEGORIES.get(entry.category, entry.category)}：{entry.text}")
                    item.setData(Qt.ItemDataRole.UserRole, entry.id)
                    item.setData(int(Qt.ItemDataRole.UserRole)+1, entry.category)
                    item.setData(int(Qt.ItemDataRole.UserRole)+2, entry.text)
                    self.items.addItem(item)
            except ChatMemoryError as err:
                self._message(str(err))
        self.items.blockSignals(False)
        self.items.setEnabled(self.memory.enabled)
        self.category.setEnabled(self.memory.enabled)
        self.text.setEnabled(self.memory.enabled)
        self.add_btn.setEnabled(self.memory.enabled)
        self.edit_btn.setEnabled(False)
        self.delete_btn.setEnabled(False)
        self.clear_btn.setEnabled(True)
        self.text.clear()
        self.audit_btn.setEnabled(self.memory.growth_enabled)
        self.undo_btn.setEnabled(self.memory.growth_enabled)
        self.reset_btn.setEnabled(True)
        try:
            from chat_service import growth_context, context_text
            traits = growth_context(self.memory.growth_profile()) if self.memory.growth_enabled else {}
            detail = context_text(traits).replace("\n","；") if traits else ""
        except ChatMemoryError as err:
            detail = str(err)
        self.profile.setTextFormat(Qt.TextFormat.PlainText)
        self.profile.setText("当前风格：" + (detail or ("初始风格" if self.memory.growth_enabled else "已停用；不读取成长特征")))
        if self.memory.load_error:
            self._message(self.memory.load_error)

    def _set_memory(self, enabled):
        self._call(self.memory.set_enabled, enabled)

    def _set_growth(self, enabled):
        self._call(self.memory.set_growth_enabled, enabled)

    def _selected(self, item, previous):
        self.edit_btn.setEnabled(item is not None and self.memory.enabled)
        self.delete_btn.setEnabled(item is not None and self.memory.enabled)
        if item is not None:
            self.category.setCurrentIndex(self.category.findData(item.data(int(Qt.ItemDataRole.UserRole)+1)))
            self.text.setText(item.data(int(Qt.ItemDataRole.UserRole)+2))

    def _secret_in_text(self):
        if self._forbidden_secret and self._forbidden_secret in self.text.text():
            self._message("不能把当前 API 密钥保存为记忆。")
            return True
        return False

    def _add(self):
        if self._secret_in_text():
            return
        self._call(self.memory.add, self.category.currentData(), self.text.text())

    def _edit(self):
        item = self.items.currentItem()
        if item is not None and not self._secret_in_text():
            self._call(self.memory.edit, item.data(Qt.ItemDataRole.UserRole),
                       self.category.currentData(), self.text.text())

    def _delete(self):
        item = self.items.currentItem()
        if item is not None:
            self._call(self.memory.delete, item.data(Qt.ItemDataRole.UserRole))

    def _clear(self):
        if QMessageBox.question(self, "清空本地记忆", "确认永久删除本机记录？这不会撤回服务商已接收的数据。", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self._call(self.memory.clear_memories)

    def _audit(self):
        try:
            status = self.memory.growth_status()
        except ChatMemoryError as err:
            self._message(str(err))
            return
        labels = {"garden":"庭院", "fiction":"小说", "technology":"技术", "games":"游戏",
                  "tone":"语气", "detail":"详略", "interest:garden":"庭院兴趣",
                  "interest:fiction":"小说兴趣", "interest:technology":"技术兴趣",
                  "interest:games":"游戏兴趣", "tone:playful":"俏皮语气",
                  "tone:serious":"认真语气", "detail:brief":"简洁", "detail:detailed":"详尽"}
        lines = ["成长依据多次成功的独立对话，不保存聊天原文。"]
        for signal, meta in status.get("progress", {}).items():
            if signal in labels:
                lines.append(f"{labels[signal]}：{meta.get('count',0)}/{meta.get('required',3)} 次有效证据")
        for entry in status.get("history", [])[-12:]:
            label = labels.get(entry.get("signal"), labels.get(entry.get("feature"), "风格"))
            lines.append(f"{str(entry.get('at',''))[:16]} · {label} {entry.get('from')} → {entry.get('to')}")
        if len(lines) == 1:
            lines.append("暂时没有成长记录。")
        box = QMessageBox(self)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setWindowTitle("本地成长记录")
        box.setText("\n".join(lines))
        box.exec()

    def _purge(self):
        if QMessageBox.question(self, "彻底清除本地资料",
                "永久删除本机长期记忆、成长及回退记录，关闭两项授权？不影响游戏存档。",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self._call(self.memory.clear_all)

    def _undo(self):
        self._call(self.memory.rollback_growth)

    def _reset(self):
        if QMessageBox.question(self, "恢复初始风格", "清除已累积的成长与回退记录？核心人设一直不变。", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self._call(self.memory.reset_growth)
