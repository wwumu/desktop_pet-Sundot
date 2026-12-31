"""Optional chat dialog. All API configuration and history are session-only."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import time
import re
from uuid import uuid4
from typing import Callable, Mapping
from urllib.parse import urlsplit

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFormLayout, QFrame, QHBoxLayout,
    QLabel, QLineEdit, QPlainTextEdit, QPushButton, QScrollArea, QSpinBox, QMessageBox,
    QVBoxLayout, QWidget,
)

from chat_service import (
    MAX_USER_CHARS, ChatConfig, ChatError, ChatResponse, ChatService, IntentGate,
    bounded_history, context_text, normalize_endpoint, public_context,
    DEFAULT_HISTORY_MODE, STORAGE_HISTORY_MODE, HISTORY_PROFILES, memory_context, growth_context,
)

_STYLE = """
QDialog { background: #f7f2e8; color: #3f4433; }
QWidget { color: #3f4433; font-family:'Microsoft YaHei UI','Segoe UI'; font-size: 12px; }
QFrame#card { background: #fffcf4; border: 1px solid #d8c9a7; border-radius: 12px; }
QLabel#title { color: #56703b; font-size: 21px; font-weight: bold; }
QLabel#muted { color: #706d5f; }
QLabel#status { color: #536a38; font-weight: bold; }
QLabel#status[warning="true"] { color: #9b6235; }
QLineEdit,QPlainTextEdit,QSpinBox,QComboBox {
  background: #fffdf8; border: 1px solid #d5c8a8; border-radius: 7px; padding: 5px;
  selection-background-color: #aeba8c; color:#353d2a;
}
QPlainTextEdit { padding: 8px; }
QPushButton {
  background: #eee4ce; border: 1px solid #cabd97; border-radius: 7px; padding: 6px 10px;
}
QPushButton:hover { background: #e3e6ce; }
QPushButton#primary { background: #8c9e59; color: #fffdee; border-color: #74864a; font-weight: bold; }
QPushButton#primary:hover { background: #7e914b; }
QPushButton:disabled { color: #9e998b; background: #e6e0d4; border-color: #d8ccba; }
QScrollArea { background: #fffcf4; border: none; }
QWidget#configFields { background: #fffcf4; }
"""


class ChatPanel(QDialog):
    """Use from a *user-opened* menu; no constructor or show event sends a request.

    context_provider() may return public GameState facts; they are only read
    for an explicitly opted-in send (or a separately confirmed local inspection).
    action_handler(action, args) is called only after a local confirmation, and
    should itself check the fixed allowed enum before mapping to GameState.
    """

    def __init__(self, context_provider: Callable[[], Mapping] | None = None,
                 action_handler: Callable[[str, dict], object] | None = None,
                 parent: QWidget | None = None, *, data_root: Path | str | None = None,
                 service: ChatService | None = None, minimum_send_gap: float = 1.5,
                 activity_identity: Callable[[], str | None] | None = None):
        super().__init__(parent)
        self.setWindowTitle("Sundot · 小小闲聊")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setStyleSheet(_STYLE)
        self.resize(540, 690)
        self.setMinimumSize(370, 440)
        self._provider = context_provider
        self._handler = action_handler
        self._activity_identity = activity_identity
        self._request_activity = self._pending_activity = None
        # Credential/config and history exist only in process memory.
        self._config: ChatConfig | None = None
        self._last_enabled_endpoint: str | None = None
        self._history: list[dict] = []
        self._current_id: str | None = None
        self._current_text: str = ""
        self._next_send = 0.
        self._min_gap = max(0., float(minimum_send_gap))
        self._gate = IntentGate()
        self._memory = None
        if data_root is not None:
            from chat_memory import ChatMemory
            self._memory = ChatMemory(Path(data_root) / "chat-memory.json")
        self._share_memory = False
        self._share_growth = False
        self._allow_background_session = False
        self._last_confirmed_action = None
        self._offered_memories: list[str] = []
        self._session_id = uuid4().hex
        self._service = service if service is not None else ChatService(self)
        self._service.succeeded.connect(self._reply)
        self._service.failed.connect(self._error)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 13, 14, 13)
        layout.setSpacing(8)

        title = QLabel("和 Sundot 聊聊天")
        title.setObjectName("title")
        layout.addWidget(title)
        intro = QLabel("只有你主动发送消息才会联系自己选择的 API；平时的桌宠生活不需要联网。")
        intro.setObjectName("muted")
        intro.setWordWrap(True)
        layout.addWidget(intro)

        self.config_card = QFrame()
        self.config_card.setObjectName("card")
        card = QVBoxLayout(self.config_card)
        card.setContentsMargins(11, 10, 11, 10)
        heading = QLabel("连接设置 · 仅在本次应用会话有效")
        heading.setObjectName("status")
        card.addWidget(heading)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setMaximumHeight(275)
        scroll.setMinimumHeight(130)
        form_widget = QWidget()
        form_widget.setObjectName("configFields")
        form = QFormLayout(form_widget)
        form.setContentsMargins(1, 1, 1, 1)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.endpoint = QLineEdit()
        self.endpoint.setPlaceholderText("https://api.example.com/v1")
        self.endpoint.setMaxLength(600)
        self.model = QLineEdit()
        self.model.setPlaceholderText("填写服务商支持的模型名称")
        self.model.setMaxLength(160)
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setMaxLength(4096)
        self.key.setPlaceholderText("API 密钥（服务商需要时填写）")
        form.addRow("API 地址", self.endpoint)
        form.addRow("模型", self.model)
        form.addRow("密钥", self.key)
        tokens = QWidget()
        token_row = QHBoxLayout(tokens)
        token_row.setContentsMargins(0, 0, 0, 0)
        self.max_tokens = QSpinBox()
        self.max_tokens.setRange(128, 1024)
        self.max_tokens.setSingleStep(128)
        self.max_tokens.setValue(512)
        self.token_field = QComboBox()
        self.token_field.addItem("max_tokens", "max_tokens")
        self.token_field.addItem("max_completion_tokens", "max_completion_tokens")
        token_row.addWidget(self.max_tokens)
        token_row.addWidget(self.token_field, 1)
        form.addRow("单次回复上限", tokens)
        self.share_state = QCheckBox("同时分享少量公开的游戏状态")
        self.share_weather = QCheckBox("同时分享天气类别、冷热与风况（不含城市/位置）")
        self.allow_actions = QCheckBox("允许模型提出限定游戏动作（逐次确认）")
        # Every optional disclosure and action is explicitly opt-in.
        form.addRow(self.share_state)
        form.addRow(self.share_weather)
        form.addRow(self.allow_actions)
        # If no game handler is wired, only a read-only local inspect is available;
        # do not advertise other functions without their actual integration.
        self.allow_actions.setEnabled(action_handler is not None)
        self.endpoint.textChanged.connect(self._endpoint_changed)
        scroll.setWidget(form_widget)
        card.addWidget(scroll)
        notice = QLabel(
            "连接后，输入的消息、近期对话及你上方勾选的背景会发送给该服务商。"
            "可能产生 API 费用，服务商也可能保留数据。密钥与近期对话只驻内存，不写存档、日志或 Git；本地记忆另行授权。"
            "改换 API 地址会清除背景分享与游戏动作勾选，请重新选择。"
            "停用/清空会取消待处理请求；取消不能保证服务商不计费。"
        )
        notice.setObjectName("muted")
        notice.setWordWrap(True)
        card.addWidget(notice)
        buttons = QHBoxLayout()
        self.enable_button = QPushButton("启用本次连接")
        self.enable_button.setObjectName("primary")
        self.disable_button = QPushButton("停用并清空")
        self.disable_button.setEnabled(False)
        self.settings_button = QPushButton("收起设置")
        buttons.addWidget(self.enable_button, 1)
        buttons.addWidget(self.disable_button)
        buttons.addWidget(self.settings_button)
        card.addLayout(buttons)
        layout.addWidget(self.config_card)

        summary = QHBoxLayout()
        self.status_label = QLabel("离线 · 未启用 API")
        self.status_label.setWordWrap(True)
        self.status_label.setObjectName("status")
        self.show_settings = QPushButton("连接设置")
        self.show_settings.setVisible(False)
        summary.addWidget(self.status_label, 1)
        self.memory_button = QPushButton("记忆与成长")
        self.memory_button.setEnabled(self._memory is not None)
        summary.addWidget(self.memory_button)
        summary.addWidget(self.show_settings)
        layout.addLayout(summary)

        history_row = QHBoxLayout()
        history_row.addWidget(QLabel("上下文"))
        self.history_mode = QComboBox()
        self.history_mode.addItem("轻量 · 6轮 / 6200字", "light")
        self.history_mode.addItem("日常 · 16轮 / 16000字", "daily")
        self.history_mode.addItem("长聊 · 24轮 / 24000字", "long")
        self.history_mode.setCurrentIndex(self.history_mode.findData(DEFAULT_HISTORY_MODE))
        history_row.addWidget(self.history_mode, 1)
        layout.addLayout(history_row)
        self.history_hint = QLabel()
        self.history_hint.setObjectName("muted")
        self.history_hint.setWordWrap(True)
        self.history_hint.setToolTip(
            "每次主动发送会向所选 API 重复发送保留的完整问答，可能产生输入费用。"
            "会话内最多保留24轮、24000字；缩短档位不删除缓存，调长可重新发送较早内容。"
            "清空对话、停用或退出会清除应用内存历史，无法删除服务商已经收到的数据。"
        )
        layout.addWidget(self.history_hint)
        preview_row = QHBoxLayout()
        self.memory_hint = QLabel()
        self.memory_hint.setObjectName("muted")
        self.memory_hint.setWordWrap(True)
        self.memory_hint.setTextFormat(Qt.TextFormat.PlainText)
        self.memory_hint.hide()
        self.preview_button = QPushButton("查看本次背景")
        self.preview_button.hide()
        preview_row.addWidget(self.memory_hint, 1)
        preview_row.addWidget(self.preview_button)
        layout.addLayout(preview_row)

        self.transcript = QPlainTextEdit()
        self.transcript.setReadOnly(True)
        self.transcript.setMaximumBlockCount(160)
        self.transcript.setPlaceholderText("喵~ 先设置你自己的 API，再来聊天吧。")
        self.transcript.setMinimumHeight(115)
        layout.addWidget(self.transcript, 1)

        self.proposal_card = QFrame()
        self.proposal_card.setObjectName("card")
        proposal_layout = QVBoxLayout(self.proposal_card)
        proposal_layout.setContentsMargins(8, 8, 8, 8)
        self.proposal_label = QLabel()
        self.proposal_label.setWordWrap(True)
        proposal_layout.addWidget(self.proposal_label)
        proposal_btns = QHBoxLayout()
        self.approve_button = QPushButton("确认本次游戏动作")
        self.approve_button.setObjectName("primary")
        self.discard_button = QPushButton("暂时不要")
        proposal_btns.addWidget(self.approve_button, 1)
        proposal_btns.addWidget(self.discard_button)
        proposal_layout.addLayout(proposal_btns)
        self.proposal_card.hide()
        layout.addWidget(self.proposal_card)

        self.input = QLineEdit()
        self.input.setMaxLength(MAX_USER_CHARS)
        self.input.setPlaceholderText("说句话吧……")
        layout.addWidget(self.input)

        footer = QHBoxLayout()
        self.clear_button = QPushButton("清空对话")
        self.cancel_button = QPushButton("取消请求")
        self.send_button = QPushButton("发送")
        self.send_button.setObjectName("primary")
        self.send_button.setEnabled(False)
        self.cancel_button.setEnabled(False)
        footer.addWidget(self.clear_button)
        footer.addWidget(self.cancel_button)
        footer.addStretch()
        footer.addWidget(self.send_button)
        layout.addLayout(footer)

        self.enable_button.clicked.connect(self.enable_connection)
        self.disable_button.clicked.connect(self.disable_connection)
        self.settings_button.clicked.connect(lambda: self._set_settings_visible(False))
        self.show_settings.clicked.connect(lambda: self._set_settings_visible(True))
        self.send_button.clicked.connect(self.send_current)
        self.input.returnPressed.connect(self.send_current)
        self.clear_button.clicked.connect(self.clear_history)
        self.cancel_button.clicked.connect(self.cancel_request)
        self.approve_button.clicked.connect(self.confirm_action)
        self.discard_button.clicked.connect(self.discard_action)
        self.history_mode.currentIndexChanged.connect(self._change_history_mode)
        self.memory_button.clicked.connect(self.open_memory_settings)
        self.preview_button.clicked.connect(self.show_background_preview)
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(160)
        self._preview_timer.timeout.connect(self._update_memory_hint)
        self.input.textChanged.connect(lambda _: self._preview_timer.start())
        self._update_controls()

    def _set_settings_visible(self, visible: bool) -> None:
        self.config_card.setVisible(visible)
        self.show_settings.setVisible(not visible)

    def _status(self, text: str, warning: bool = False) -> None:
        self.status_label.setTextFormat(Qt.TextFormat.PlainText)
        self.status_label.setText(text)
        self.status_label.setProperty("warning", warning)
        self.status_label.style().unpolish(self.status_label)
        self.status_label.style().polish(self.status_label)

    def _append(self, speaker: str, text: str) -> None:
        # QPlainTextEdit never interprets provider/user text as HTML or hyperlinks.
        self.transcript.appendPlainText(f"{speaker}：{text}\n")
        scrollbar = self.transcript.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())

    def _history_summary(self) -> None:
        mode = self._config.history_mode if self._config is not None else self.history_mode.currentData()
        if mode not in HISTORY_PROFILES:
            mode = DEFAULT_HISTORY_MODE
        retained = bounded_history(self._history, mode)
        n = len(retained) // 2
        chars = sum(len(msg["content"]) for msg in retained)
        max_pairs, max_chars = HISTORY_PROFILES[mode]
        self.history_hint.setText(
            f"下次发送历史：{n}/{max_pairs} 轮，{chars}/{max_chars} 字。"
            "完整问答重复发送可能计费；本次会话缓存至24轮/24000字，调长可恢复，清空即删除。"
        )

    def _change_history_mode(self, _index: int) -> None:
        mode = self.history_mode.currentData()
        if mode not in HISTORY_PROFILES:
            return
        if self._config is not None:
            if self._current_id is not None:
                # The selected mode is immutable for an in-flight send.
                self.history_mode.blockSignals(True)
                self.history_mode.setCurrentIndex(self.history_mode.findData(self._config.history_mode))
                self.history_mode.blockSignals(False)
                return
            self._config = replace(self._config, history_mode=mode)
        self._history_summary()

    def _update_controls(self) -> None:
        enabled = self._config is not None
        busy = self._current_id is not None
        for control in (self.endpoint, self.model, self.key, self.max_tokens,
                        self.token_field, self.share_state, self.share_weather):
            control.setEnabled(not enabled)
        self.allow_actions.setEnabled(not enabled and self._handler is not None)
        self.enable_button.setEnabled(not enabled)
        self.disable_button.setEnabled(enabled)
        self.cancel_button.setEnabled(busy)
        self.send_button.setEnabled(enabled and not busy)
        self.input.setEnabled(enabled and not busy)
        self.history_mode.setEnabled(not busy)
        self.memory_button.setEnabled(self._memory is not None and not busy)
        self._history_summary()
        self._update_memory_hint()
        if not enabled:
            self._status("离线 · 未启用 API")

    @property
    def active(self) -> bool:
        return self._config is not None

    def _endpoint_changed(self, value: str) -> None:
        if self._last_enabled_endpoint is None:
            return
        try:
            endpoint = normalize_endpoint(value)
        except ChatError:
            endpoint = None
        if endpoint != self._last_enabled_endpoint:
            for option in (self.share_state, self.share_weather, self.allow_actions):
                option.setChecked(False)

    def enable_connection(self) -> None:
        if self._config is not None:
            return
        try:
            config = ChatConfig.from_user(
                self.endpoint.text(), self.model.text(), self.key.text(),
                max_tokens=self.max_tokens.value(),
                token_field=self.token_field.currentData(),
                share_state=self.share_state.isChecked(),
                share_weather=self.share_weather.isChecked(),
                enable_tools=self.allow_actions.isChecked() and self._handler is not None,
                history_mode=self.history_mode.currentData(),
            )
        except ChatError as e:
            self._status(str(e), True)
            return
        self._config = config
        self._last_enabled_endpoint = config.endpoint
        self.transcript.setPlaceholderText("喵~ 说说今天想聊些什么吧。")
        # Remove the visible password input; only the ephemeral config keeps it.
        self.key.clear()
        self.key.setPlaceholderText("密钥仅本次应用会话有效")
        self._service.reset()
        self._update_controls()
        self._status(f"已启用 · {urlsplit(config.endpoint).hostname} · 等待发送")
        self._set_settings_visible(False)
        self.input.setFocus()

    def _stop_request(self) -> None:
        self._current_id = None
        self._current_text = ""
        self._request_activity = None
        self._service.cancel(notify=False)

    def _discard(self) -> None:
        self._gate.discard()
        self._pending_activity = None
        self.proposal_card.hide()
        self.proposal_label.clear()

    def disable_connection(self) -> None:
        self._stop_request()
        self._service.reset()
        self._discard()
        self._config = None
        self.transcript.setPlaceholderText("喵~ 先设置你自己的 API，再来聊天吧。")
        self._share_memory = False
        self._share_growth = False
        self._allow_background_session = False
        self._last_confirmed_action = None
        self._offered_memories.clear()
        self.key.clear()
        self.key.setPlaceholderText("API 密钥（服务商需要时填写）")
        self._history.clear()
        self.transcript.clear()
        self.input.clear()
        self._update_controls()
        self._set_settings_visible(True)

    def clear_history(self) -> None:
        self._stop_request()
        self._discard()
        self._history.clear()
        self._last_confirmed_action = None
        self._allow_background_session = False
        self._offered_memories.clear()
        self.transcript.clear()
        self.input.clear()
        self._update_controls()
        if self._config is not None:
            self._status("对话已清空 · 等待发送")

    def cancel_request(self) -> None:
        if self._current_id is not None:
            self._stop_request()
            self._append("提示", "已取消。服务商可能已经处理本次请求，不会自动重试。")
        self._update_controls()
        if self._config is not None:
            self._status("等待发送")

    def _safe_context(self, config: ChatConfig) -> Mapping | None:
        if not (config.share_state or config.share_weather):
            return None
        try:
            result = self._provider() if self._provider is not None else {}
            context = dict(result) if isinstance(result, Mapping) else {}
            context.pop("confirmed_game_action", None)  # Only our own receipt may supply this fact.
            if config.share_state and self._last_confirmed_action is not None:
                context["confirmed_game_action"] = self._last_confirmed_action.copy()
            return context
        except Exception:
            # Never expose a provider/callback exception, which may contain private details.
            self._append("提示", "未能读取游戏背景，本次只发送文字和近期对话。")
            return None

    def _plain_confirm(self, title, message):
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(message)
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        return box.exec() == QMessageBox.StandardButton.Yes

    def open_memory_settings(self):
        if self._memory is None or self._current_id is not None:
            return
        from chat_memory_panel import MemoryPanel
        panel = MemoryPanel(self._memory, self, style=_STYLE,
                            share_memory=self._share_memory, share_growth=self._share_growth,
                            forbidden_secret=self._config.api_key if self._config else self.key.text().strip(),
                            allow_session=self._allow_background_session, connected=self.active)
        panel.exec()
        self._share_memory = panel.share_memory.isChecked() and self._memory.enabled
        self._share_growth = panel.share_growth.isChecked() and self._memory.growth_enabled
        self._allow_background_session = (self.active and panel.allow_session.isChecked()
                                          and (self._share_memory or self._share_growth))
        panel.deleteLater()
        self._offered_memories.clear()
        self._update_memory_hint()

    def _selected_background(self, config, text):
        """No record/file access when neither share option is active."""
        if self._memory is None or not text.strip():
            return (), {}, [], {}
        entries = ()
        profile = {}
        if self._share_memory and self._memory.enabled:
            entries = tuple((item.category, item.text) for item in self._memory.retrieve(text, limit=5, max_chars=800))
        if self._share_growth and self._memory.growth_enabled:
            profile = self._memory.growth_for_prompt()
        return entries, profile, memory_context(entries, config.api_key) if entries else [], growth_context(profile)

    def _background_text(self, config, safe_entries, safe_growth):
        parts = [f"本次会发送给 {urlsplit(config.endpoint).hostname} 的额外背景："]
        parts.extend(f"{row['类别']}：{row['摘要']}" for row in safe_entries)
        if safe_growth:
            parts.append("成长风格：" + context_text(safe_growth))
        parts.append("只用于当前聊天；不会上传记忆来源、原始聊天档案、私密资料或额外调用模型。")
        return "\n".join(parts)

    def _update_memory_hint(self):
        config = self._config
        if config is None or not (self._share_memory or self._share_growth) or self._memory is None:
            self.memory_hint.hide()
            self.preview_button.hide()
            return
        from chat_memory import ChatMemoryError
        try:
            _, _, entries, growth = self._selected_background(config, self.input.text())
        except ChatMemoryError:
            self.memory_hint.setText("本地可选背景读取失败，本次不会发送。")
            self.memory_hint.show()
            self.preview_button.hide()
            return
        detail = "；".join(item["摘要"] for item in entries)[:65]
        profile = "、成长风格" if growth else ""
        direct = "本连接直接分享" if self._allow_background_session else "发送前逐次确认"
        self.memory_hint.setText(f"待发送可选背景：{len(entries)} 条记忆{profile}（{direct}）"
                                 + (f" · {detail}" if detail else ""))
        self.memory_hint.show()
        self.preview_button.setVisible(bool(entries or growth))
        self.preview_button.setEnabled(self._current_id is None)

    def show_background_preview(self):
        if self._config is None:
            return
        from chat_memory import ChatMemoryError
        try:
            _, _, entries, growth = self._selected_background(self._config, self.input.text())
        except ChatMemoryError:
            self._status("无法读取本地记忆/成长。", True)
            return
        if entries or growth:
            box = QMessageBox(self)
            box.setTextFormat(Qt.TextFormat.PlainText)
            box.setWindowTitle("本次可选背景预览")
            box.setText(self._background_text(self._config, entries, growth))
            box.exec()

    def _memory_preview(self, config, text):
        """Recompute exact selected data at send time, never surprise-upload."""
        if self._memory is None:
            return config, (), {}
        from chat_memory import ChatMemoryError
        try:
            entries, profile, safe_entries, safe_growth = self._selected_background(config, text)
        except ChatMemoryError:
            self._status("无法读取本地记忆/成长；没有发送请求。", True)
            return None, (), {}
        if (safe_entries or safe_growth) and not self._allow_background_session:
            message = self._background_text(config, safe_entries, safe_growth)
            if not self._plain_confirm("本次可选背景预览", message + "\n确认本次分享并发送？选择「否」则取消本次发送。"):
                self._status("已取消本次发送；没有联系 API。")
                return None, (), {}
        return replace(config, share_memory=bool(safe_entries), share_growth=bool(safe_growth)), entries, profile

    def _remember_after_reply(self, request_id: str, text: str):
        if self._memory is None:
            return
        from chat_memory import ChatMemoryError, validate_memory
        if self._memory.growth_enabled:
            try:
                if self._memory.observe_success(request_id, text, session_id=self._session_id):
                    self._append("本地提示", "聊天风格发生了一点变化。可在「记忆与成长」查看或回退。")
            except ChatMemoryError:
                self._append("提示", "本地成长记录未确认更新。")
        if not self._memory.enabled:
            return
        # Only candidate from a player's explicitly phrased current message,
        # never from a model reply, prior transcript or unseen system content.
        normalized = text.strip()
        explicit = normalized.startswith(("记住：", "记住:", "记住我喜欢", "记住我不喜欢", "记住我偏好"))
        if normalized.startswith(("记住：", "记住:")):
            candidate = normalized[3:].strip()
        elif explicit:
            candidate = normalized[2:].strip()
        elif len(normalized) <= 80 and re.fullmatch(
                r"我(?:很喜欢|更喜欢|最喜欢|不太喜欢|不喜欢|偏爱|更偏爱|偏好|喜欢)[^。！？!?；;\r\n]{2,60}[。！!]?",
                normalized) and not any(marker in normalized for marker in ("你觉得","是不是","吗","如果","假设","举例")):
            # Narrow clear first-person statements; questions and long chats
            # are not inferred as lasting preferences.
            candidate = normalized
        else:
            return
        if not candidate or (self._config and self._config.api_key and self._config.api_key in candidate):
            return
        category = "preference" if (not explicit or candidate.startswith(("我喜欢","我不喜欢","我偏好","我习惯","我很喜欢","我更喜欢","我偏爱"))) else "topic"
        try:
            candidate = validate_memory(category, candidate)
        except ChatMemoryError:
            self._append("本地提示", "这条内容不适合存入非敏感长期记忆。")
            return
        # Avoid repeatedly offering the same preference; this short in-memory
        # list is not a permanent memory. Never store a denied candidate on disk.
        try:
            if candidate in self._offered_memories or any(entry.text == candidate for entry in self._memory.entries()):
                return
        except ChatMemoryError:
            return
        self._offered_memories = (self._offered_memories + [candidate])[-32:]
        if self._plain_confirm("保存一条本地记忆？", f"以下来自你刚才的明确陈述：\n{candidate}\n仅保存在本机。是否保存？"):
            try:
                self._memory.add(category, candidate)
                self._append("本地提示", "已保存这条记忆；不会自动上传。")
            except ChatMemoryError as err:
                self._append("本地提示", str(err))

    def send_current(self) -> None:
        if not self.isVisible() or self._config is None or self._current_id is not None:
            return
        text = self.input.text().strip()
        if not text:
            return
        if time.monotonic() < self._next_send:
            self._status("发送过快，请稍等一下。", True)
            return
        config, entries, growth = self._memory_preview(self._config, text)
        if config is None:
            return
        self._discard()
        context = self._safe_context(config)
        # Local identity only: never include a task ID or clock in the model payload.
        activity = self._activity_identity() if config.enable_tools and self._activity_identity else None
        try:
            rid = self._service.send(config, self._history, text, context, memories=entries, growth=growth)
        except ChatError as e:
            self._status(str(e), True)
            return
        self._next_send = time.monotonic() + self._min_gap
        self._current_id, self._current_text = rid, text
        self._request_activity = activity
        self._append("你", text)
        if self._allow_background_session and (config.share_memory or config.share_growth):
            remembered = len(memory_context(entries, config.api_key)) if config.share_memory else 0
            self._append("本地提示", f"此次主动发送分享了 {remembered} 条相关记忆"
                         + ("及成长风格。" if config.share_growth else "。"))
        self.input.clear()
        self._update_controls()
        self._status("Sundot 正在想话……")

    def _reply(self, request_id: str, response: ChatResponse) -> None:
        if request_id != self._current_id or self._config is None or not self.isVisible():
            return
        text = self._current_text
        secret = self._config.api_key
        if secret and secret in text:
            text = text.replace(secret, "[密钥已屏蔽]")
        if secret and secret in response.text:
            response = ChatResponse(response.text.replace(secret, "[密钥已屏蔽]"),
                                    response.intent, response.rejected_tools, response.token_count)
        self._current_id = None
        self._current_text = ""
        activity, self._request_activity = self._request_activity, None
        self._append("Sundot", response.text)
        if response.rejected_tools:
            self._append("提示", "不支持或不合规的模型操作已被拦截，未调用任何本地功能。")
        self._history = bounded_history(self._history + [
            {"role": "user", "content": text},
            {"role": "assistant", "content": response.text},
        ], STORAGE_HISTORY_MODE)
        if response.intent and self._config.enable_tools and self._handler is not None:
            pending = self._gate.propose(request_id, response.intent)
            if pending is not None:
                self._pending_activity = activity if pending.intent.action == "cancel_activity" else None
                self.proposal_label.setTextFormat(Qt.TextFormat.PlainText)
                self.proposal_label.setText(
                    f"Sundot 想要：{pending.intent.label}。\n这是模型提出的建议。"
                    "确认后才在本地执行一次，不会再向 API 自动发送游戏结果。"
                )
                self.proposal_card.show()
        self._remember_after_reply(request_id, text)
        self._update_controls()
        self._status(
            f"等待发送 · 服务商报告本次 {response.token_count} tokens"
            if response.token_count is not None else "等待发送"
        )

    def _error(self, request_id: str, text: str) -> None:
        if request_id != self._current_id:
            return
        self._current_id = None
        self._current_text = ""
        self._request_activity = None
        self._append("提示", text)
        self._update_controls()
        if self._config is not None:
            self._status("请求未完成 · 可手动再试", True)

    def _run_intent(self, action: str, args: dict) -> object:
        if action == "inspect_pet":
            if self._provider is None:
                return {"ok": False, "text": "没有连接游戏状态。"}
            facts = public_context(self._provider(), share_state=True, share_weather=False)
            return {"ok": bool(facts), "text": context_text(facts)}
        if self._handler is None:
            return {"ok": False, "text": "没有连接本地游戏动作。"}
        # Only called by the confirmation gate (with revalidated enums).
        if action == "cancel_activity" and self._activity_identity is not None:
            if self._pending_activity is None or self._activity_identity() != self._pending_activity:
                return {"ok": False, "text": "刚才的安排已变化，没有取消其他活动。"}
        result = self._handler(action, args)
        if action == "cancel_activity" and isinstance(result, Mapping):
            if result.get("event") == "activity_complete":
                # The requested task reached its deadline before confirmation.
                # Preserve its actual reward/receipt, but do not claim a cancellation.
                return {"ok": False, "text": result.get("text", "活动已自然完成。") + "这项安排没有被取消。"}
            if self._activity_identity is not None and result.get("event") != "activity_cancel":
                return {**result, "ok": False}
        return result

    def confirm_action(self) -> None:
        config, pending = self._config, self._gate.pending
        if not self.isVisible() or config is None or not config.enable_tools or pending is None:
            return
        self.proposal_card.hide()
        self.proposal_label.clear()
        result = self._gate.confirm(pending.operation_id, self._run_intent)
        self._pending_activity = None
        if result.get("ok") is True and pending.intent.action != "inspect_pet":
            self._last_confirmed_action = {"action":pending.intent.action, "args":pending.intent.arguments()}
        self._append("本地结果", result["text"])
        # Never append raw local results to API history or call the model again.

    def discard_action(self) -> None:
        if self._gate.pending is not None:
            self._append("提示", "已放下这件小事。没有执行游戏操作。")
        self._discard()

    def hideEvent(self, event) -> None:
        if self._current_id is not None:
            self._append("提示", "聊天窗口关闭，本次请求已取消，不会后台继续发送。")
        self._stop_request()
        self._discard()
        self._update_controls()
        if self._config is not None:
            self._status("等待发送")
        super().hideEvent(event)

    def shutdown(self) -> None:
        """Called when the owning app quits; discard all process-local data."""
        self.disable_connection()
        self.endpoint.clear()
        self.model.clear()
        self.close()
