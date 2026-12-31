"""Sundot's Windows desktop entry point. All runtime data stays with the app."""

from __future__ import annotations

import argparse
import json
import logging
import math
import os
import shutil
from collections import deque
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
import sys
import time
from tempfile import NamedTemporaryFile, TemporaryDirectory

from PySide6.QtCore import QEvent, QObject, QLockFile, QPoint, QTimer, Qt
from PySide6.QtGui import QActionGroup, QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QScrollArea, QSystemTrayIcon

APP_NAME = "Sundot"
LOG = logging.getLogger(APP_NAME)

# Context shared with the optional chat is a tiny, typed game-only snapshot.
# Keep the boundaries explicit here as well as in chat_service.public_context.
_CHAT_PHASES = frozenset(("dawn","morning","noon","afternoon","dusk","evening","night"))
_CHAT_ACTIVITIES = frozenset(("read","garden","nap","shop"))
_CHAT_FOODS = ("cookie","seed","cake")
_CHAT_IDLE_BEHAVIORS = frozenset((
    "blanket","cushion","diary","fold_paper","garden","groom","groom_tail",
    "mirror","observe","play","read","roly_poly","shift_pose","stretch","tea","yawn",
))
_CHAT_FLOWERS = frozenset(("sunflower","daisy","violet","poppy","bluebell","moonflower"))
_CHAT_VISITORS = frozenset(("sparrow","bee","ladybug","butterfly","moth","frog"))
_CHAT_HABITS = ("read","garden","play","rest")
_CHAT_RECENT_SECONDS = 6 * 60 * 60

MENU_STYLE = """
QMenu {
    background: #fff9ed;
    border: 1px solid #ddc9a4;
    color: #423b2f;
    font-size: 13px;
    padding: 6px;
}
QMenu::item {
    padding: 7px 24px 7px 22px;
    border-radius: 6px;
}
QMenu::item:selected { background: #e6ecd5; color: #303d2b; }
QMenu::item:disabled { color: #8b7655; }
QMenu::separator {
    height: 1px;
    background: #ecdfc8;
    margin: 4px 8px;
}
"""

SIZES = (
    ("小巧 · 75%", 0.75),
    ("标准 · 100%", 1.0),
    ("放大 · 125%", 1.25),
    ("大号 · 150%", 1.5),
)


def installation_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def asset_root() -> Path:
    return Path(getattr(sys, "_MEIPASS", installation_root())) / "assets"


def persistent_data_root(install: Path, frozen: bool) -> Path:
    """Keep V2 progress away from V1, and copied green releases portable."""
    install = Path(install)
    if not frozen:
        return install / "data_v2"
    if install.name.casefold() == "sundot" and install.parent.name.casefold() in {"dist", "dist_v2", "dist_v2_1", "dist_v3", "dist_v4", "dist_v4_1", "dist_v4_2", "dist_v4_2_1", "dist_v4_2_2", "dist_v4_3", "dist_v4_4"}:
        project = install.parent.parent
        if (project / "main.py").is_file() and (project / "build.cmd").is_file():
            return project / "data_v2"
    return install / "data"


LEGACY_FILES = ("path_history.json", "path_history.json.bak", "path_history.bak",
                "catch_history.json", "catch_history.json.bak", "catch_history.bak",
                "save.json.bak", "save.json")


def migrate_legacy_save(legacy: Path, target: Path) -> list[str]:
    """With both instance locks held, copy only whitelisted V1 progress.

    Stage each file next to its destination before atomically renaming;
    skip existing V2 progress and recovery backups, never modify V1.
    """
    pending = target / ".migration-v1-pending"
    resume = pending.exists()
    if not resume and ((target / "save.json").exists() or (target / "save.json.bak").exists()):
        return []
    if not resume and not any((legacy / filename).is_file() for filename in LEGACY_FILES):
        return []
    # A failed or interrupted copy can resume: a V1 backup already copied by
    # this pending transaction must not be mistaken for a completed V2 save.
    if not resume:
        pending.touch(exist_ok=False)
    copied = []
    for filename in LEGACY_FILES:
        source, dest = legacy / filename, target / filename
        if not source.is_file() or dest.exists():
            continue
        temp = None
        try:
            with source.open("rb") as f, NamedTemporaryFile(dir=target, prefix=".migration-", delete=False) as out:
                temp = Path(out.name)
                shutil.copyfileobj(f, out)
                out.flush()
                os.fsync(out.fileno())
            if dest.exists():
                continue
            try:
                # On Windows rename fails rather than replacing an existing file.
                os.rename(temp, dest)
                copied.append(filename)
            except FileExistsError:
                pass
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)
    pending.unlink(missing_ok=True)
    return copied


def garden_refresh_signature(data: dict) -> str:
    """Visible garden changes, excluding continuously growing cell progress."""
    from garden_ecology import ecology_summary
    snapshot = {key: data.get(key) for key in (
        "pots", "slots", "seeds", "blooms", "decor", "badges", "journal", "memories",
    )}
    snapshot["ecology"] = ecology_summary(data)
    return json.dumps(snapshot, ensure_ascii=False, sort_keys=True)


def app_icon(assets: Path) -> QIcon:
    """Use the artwork if available; retain a recognizable tray icon regardless."""
    for name in ("sundot.ico", "sundot.png"):
        path = assets / name
        if path.is_file():
            icon = QIcon(str(path))
            if not icon.isNull():
                return icon
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#dcaa54"))
    for index in range(8):
        angle = math.tau * index / 8
        x, y = 32 + 19 * math.cos(angle), 32 + 19 * math.sin(angle)
        painter.drawEllipse(QPoint(round(x), round(y)), 11, 11)
    painter.setBrush(QColor("#6b4d39"))
    painter.drawEllipse(QPoint(32, 32), 14, 14)
    painter.setBrush(QColor("#fff1c7"))
    for x in (27, 37):
        painter.drawEllipse(QPoint(x, 31), 2, 3)
    painter.end()
    return QIcon(pixmap)


class SundotApp(QObject):
    def __init__(self, app: QApplication, data_root: Path, *, use_tray: bool = True):
        super().__init__()
        from pet import PetWindow
        from state import GameState
        from daily_life import DailyLife
        from daily_journal import DailyJournal

        self.app = app
        self.assets = asset_root()
        self.data_root = data_root
        self.first_visit = not (data_root / "save.json").exists() and not (data_root / "save.json.bak").exists()
        self.state = GameState(data_root / "save.json")
        # Settle completed activities without charging hunger for offline time.
        self.last_life_result = self.state.life_tick(online=False)
        self.daily = DailyLife(data_root / "daily-life.json")
        self.journal=DailyJournal(data_root)
        self._social_completed_ids=deque(maxlen=32)
        # Offline *actual* scheduled completions are legitimate domain
        # receipts. We never reconstruct guessed activities/flowers.
        self._drain_journal_outbox()
        # Historical progress is a baseline, not a current encounter. Do not
        # create new memories for events that happened during a closed session.
        self._observed_flowers = set(self.state.desktop_context().get("flower_discovered",()))
        # Recent *observed* successful activity receipts only, in this session.
        # Not a duplicate game log, not persisted, never includes raw time/ID
        # in the outbound snapshot. Flowers/visitors use the existing memories.
        self._chat_recent_activities = deque(maxlen=3)
        self._weather_controller = None
        self._weather_transition = None
        self._weather_transition_seen = []
        self.panels = {}
        self._garden_sign = None
        self._stopping = False
        self._panel_scene_timer = QTimer(self)
        self._panel_scene_timer.setSingleShot(True)
        self._panel_scene_timer.timeout.connect(self.sync_scene_blocker)
        self._ambient_visits = 0

        self.icon = app_icon(self.assets)
        self.app.setWindowIcon(self.icon)
        self.pet = PetWindow(
            self.assets, self.state.settings, self.perform_action,
            self.open_menu, self.store_position,daily=self.daily,
            on_journal=self._journal_event,on_social_complete=self._social_completed,
        )
        from weather_service import WeatherController
        self._weather_controller=WeatherController(self.data_root,parent=self.app)
        self._weather_controller.changed.connect(self._weather_changed)
        self._weather_controller.set_suspended(True)
        self.menu = self.make_menu()
        self.tray = None
        if use_tray and QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QSystemTrayIcon(self.icon, app)
            self.tray.setToolTip("Sundot · 小小向日葵庭院")
            self.tray.setContextMenu(self.menu)
            self.tray.activated.connect(self.tray_activated)
            self.tray.show()
        self.menu.aboutToShow.connect(self.sync_menu)
        self.menu.aboutToShow.connect(self._menu_opened)
        self.menu.aboutToHide.connect(lambda: QTimer.singleShot(0, self.sync_scene_blocker))
        self.sync_menu()
        self.app.aboutToQuit.connect(self.shutdown)
        # A small transparent desktop companion is the only startup window.
        self.pet.show()
        self.sync_weather_lifecycle()
        self.sync_pet_life()
        self.life_timer = QTimer(self.app, interval=15000)
        self.life_timer.timeout.connect(self.tick_life)
        self.life_timer.start()
        if self.first_visit:
            self.persist()
            QTimer.singleShot(1800, self.first_hint)

    def first_hint(self) -> None:
        if self._stopping or not self.pet.isVisible() or self.panels:
            return
        settings = self.state.settings
        if settings.get("quiet", False) or not settings.get("life_bubbles", True):
            return
        # This is a short non-activating pet bubble, never a modal tutorial.
        self.pet.ambient_react("idle", "长按我试试；右键打开生活小屋和庭院，慢慢逛吧！")

    def make_menu(self) -> QMenu:
        menu = QMenu()
        menu.setStyleSheet(MENU_STYLE)
        heading = menu.addAction("✿  Sundot 的小小庭院")
        heading.setEnabled(False)
        self.status_action = menu.addAction("")
        self.status_action.setEnabled(False)
        menu.addSeparator()
        menu.addAction("摸摸头", lambda: self.perform_action("pat"))
        toys=menu.addMenu("桌边一起玩")
        toys.setStyleSheet(MENU_STYLE)
        self.toy_options={}
        for toy,label in (("ball","一起推毛线球"),("paper_butterfly","一起玩纸蝴蝶")):
            self.toy_options[toy]=toys.addAction(label,lambda checked=False,t=toy:self._social_choose(t))
        toys.addSeparator()
        self.invite_options={}
        for choice,label in (("accept","接受 Sundot 的邀请"),("later","等会儿再玩"),("decline","这次不玩啦")):
            self.invite_options[choice]=toys.addAction(label,lambda checked=False,c=choice:self._social_answer(c))
        self.stop_toy_option=toys.addAction("先收起玩具",self._social_stop)
        menu.addAction("打个招呼", lambda: self.perform_action("hello"))
        from state import LIFE_FOODS, LIFE_ACTIVITIES
        food = menu.addMenu("投喂小零食")
        food.setStyleSheet(MENU_STYLE)
        food.addAction("随手喂一份", lambda: self.perform_action("feed"))
        self.food_actions = {}
        for key, (name, _, _, _) in LIFE_FOODS.items():
            self.food_actions[key] = food.addAction(name, lambda checked=False,key=key: self.life_action("feed_food", key))
        food.addSeparator()
        food.addAction("打开餐桌或补充库存", lambda: self.open_life_tab(0))
        activities = menu.addMenu("安排日常小事")
        activities.setStyleSheet(MENU_STYLE)
        self.activity_status = activities.addAction("")
        self.activity_status.setEnabled(False)
        self.activity_actions = {}
        for key, (name, _, _, _, _) in LIFE_ACTIVITIES.items():
            self.activity_actions[key] = activities.addAction(name, lambda checked=False,key=key: self.life_action("begin_activity", key))
        self.cancel_activity_option = activities.addAction("取消当前安排", lambda: self.life_action("cancel_activity"))
        activities.addSeparator()
        activities.addAction("查看活动计划", lambda: self.open_life_tab(1))
        menu.addSeparator()
        menu.addAction("生活小屋", lambda: self.open_panel("life"))
        menu.addAction("每天的生活日记", lambda: self.open_panel("journal"))
        menu.addAction("向日葵庭院", lambda: self.open_panel("garden"))
        menu.addAction("天气小窗（可选联网）", lambda: self.open_panel("weather"))
        menu.addAction("和 Sundot 聊天（可选 API）", lambda: self.open_panel("chat"))
        games = menu.addMenu("游乐小径")
        games.setStyleSheet(MENU_STYLE)
        games.addAction("逐光小径", lambda: self.open_panel("path"))
        games.addAction("风中的葵花籽", lambda: self.open_panel("catch"))
        from importlib.util import find_spec
        if find_spec("bouquet") is not None:
            games.addAction("花束工坊", lambda: self.open_panel("bouquet"))
        menu.addSeparator()

        options = menu.addMenu("桌宠设置")
        options.setStyleSheet(MENU_STYLE)
        self.top_option = options.addAction("保持置顶")
        self.top_option.setCheckable(True)
        self.top_option.triggered.connect(
            lambda checked: self.change_setting("always_on_top", checked)
        )
        self.quiet_option = options.addAction("安静陪伴")
        self.quiet_option.setCheckable(True)
        self.quiet_option.triggered.connect(
            lambda checked: self.change_setting("quiet", checked)
        )
        self.prop_option = options.addAction("桌角小花盆")
        self.prop_option.setCheckable(True)
        self.prop_option.triggered.connect(lambda checked: self.change_setting("life_desk_prop", checked))
        self.social_option=options.addAction("情绪与桌边陪玩")
        self.social_option.setCheckable(True)
        self.social_option.triggered.connect(lambda checked:self.change_setting("life_social",checked))
        self.invite_option=options.addAction("主动邀请一起玩")
        self.invite_option.setCheckable(True)
        self.invite_option.triggered.connect(lambda checked:self.change_setting("life_invites",checked))
        options.addAction("日常陪伴设置", lambda: self.open_life_tab(3))
        sizes = options.addMenu("桌宠大小")
        sizes.setStyleSheet(MENU_STYLE)
        group = QActionGroup(sizes)
        group.setExclusive(True)
        self.size_actions = {}
        for label, value in SIZES:
            action = sizes.addAction(label)
            action.setCheckable(True)
            group.addAction(action)
            action.triggered.connect(
                lambda checked, size=value: checked and self.change_setting("size", size)
            )
            self.size_actions[value] = action
        options.addAction("移回屏幕右下角", self.reset_position)
        self.visible_option = menu.addAction("隐藏桌宠", self.toggle_pet)
        menu.addAction("退出 Sundot", self.app.quit)
        return menu

    def sync_menu(self) -> None:
        from state import LIFE_FOODS, LIFE_ACTIVITIES, life_fullness_label
        from life import activity_brief, seconds_text
        life = self.state.life
        wellbeing = life_fullness_label(life["fullness"])
        save_warning = self.state.save_warning
        self.status_action.setText(f"{wellbeing} · 零钱 {life['coins']}" +
                                   (f" · {save_warning}" if save_warning else ""))
        for key, action in self.food_actions.items():
            name, _, _, _ = LIFE_FOODS[key]
            count = life["foods"][key]
            action.setText(f"{name} · {count} 份" if count else f"{name} · 缺货")
            action.setEnabled(count > 0)
        self.activity_status.setText(activity_brief(life))
        for key, action in self.activity_actions.items():
            name, seconds, coins, _, _ = LIFE_ACTIVITIES[key]
            action.setText(f"{name} · {seconds_text(seconds)}" + (f" · +{coins}" if coins else ""))
            action.setEnabled(life["activity"] is None)
        self.cancel_activity_option.setEnabled(life["activity"] is not None)
        if self.tray is not None:
            self.tray.setToolTip("Sundot · " + activity_brief(life))
        self.top_option.setChecked(bool(self.state.settings.get("always_on_top", True)))
        self.quiet_option.setChecked(bool(self.state.settings.get("quiet", False)))
        self.prop_option.setChecked(bool(self.state.settings.get("life_desk_prop", False)))
        self.social_option.setChecked(bool(self.state.settings.get("life_social",True)))
        self.invite_option.setChecked(bool(self.state.settings.get("life_invites",True)))
        available=self.pet.social_available()
        for toy,action in self.toy_options.items():
            action.setEnabled(toy in available and self.pet.isVisible() and
                              self.state.settings.get("life_social",True) and not self.state.settings.get("quiet",False))
        invite=self.pet.social_invite()
        for action in self.invite_options.values():
            action.setEnabled(invite is not None)
            action.setVisible(invite is not None)
        self.stop_toy_option.setVisible(bool(self.pet._social.active))
        current = self.state.settings.get("size", 1.0)
        best_size = min(self.size_actions, key=lambda size: abs(size - current))
        self.size_actions[best_size].setChecked(True)
        # Hiding the only interactive surface without a tray would strand the app.
        self.visible_option.setVisible(self.tray is not None)
        self.visible_option.setText("隐藏桌宠" if self.pet.isVisible() else "显示桌宠")

    def eventFilter(self, watched, event):
        if (not self._stopping and event.type() in (QEvent.Type.Show, QEvent.Type.Hide,
                QEvent.Type.WindowStateChange) and watched in self.panels.values()):
            # QWidget panels have no QDialog.finished. Recheck all windows
            # next turn, after Qt commits this event's visibility/state.
            if not self._panel_scene_timer.isActive():
                self._panel_scene_timer.start(0)
        return super().eventFilter(watched, event)

    def sync_scene_blocker(self) -> None:
        if self._stopping:
            return
        panel_open=any(panel.isVisible() and not panel.isMinimized() for panel in self.panels.values())
        menu_open=self.menu.isVisible()
        self.pet.set_scene_blocked(menu_open or panel_open,preserve_invite=menu_open and not panel_open)

    def _menu_opened(self):
        other=any(panel.isVisible() and not panel.isMinimized() for panel in self.panels.values())
        self.pet.set_scene_blocked(True,preserve_invite=not other)

    def _social_choose(self,toy):
        def chosen():
            self.menu.hide()
            self.sync_scene_blocker()
            if not any(p.isVisible() and not p.isMinimized() for p in self.panels.values()):
                self.pet.start_social_play(toy)
        QTimer.singleShot(0,chosen)

    def _social_answer(self,choice):
        invite=self.pet.social_invite()
        if invite is None:
            return
        token=invite.token
        def answered():
            self.menu.hide()
            self.sync_scene_blocker()
            if not any(p.isVisible() and not p.isMinimized() for p in self.panels.values()):
                self.pet.social_respond(choice,token)
        QTimer.singleShot(0,answered)

    def _social_stop(self):
        def stopped():
            self.menu.hide()
            self.sync_scene_blocker()
            self.pet.stop_social_play()
        QTimer.singleShot(0,stopped)

    def open_menu(self, position: QPoint) -> None:
        self._menu_opened()
        self.menu.popup(position)

    def tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self.toggle_pet()

    def toggle_pet(self) -> None:
        # Mark the interval offline immediately; never charge hidden time.
        result = self.state.life_tick(online=False)
        self._record_receipt(result)
        if self.pet.isVisible():
            self.pet.hide()
        else:
            self.pet.show()
            self.state.sync_sleeping(self.pet.is_sleeping())
        self.sync_weather_lifecycle()
        self.refresh_life(result)
        self.sync_menu()

    def store_position(self, x: int, y: int) -> None:
        target = [int(x), int(y)]
        if self.state.settings.get("position") != target:
            self.state.settings["position"] = target
            self.persist()

    def persist(self) -> bool:
        if self.state.save() is False:
            LOG.warning("Local save could not be written.")
            return False
        return True

    def change_setting(self, key: str, value: object) -> None:
        self.state.settings[key] = value
        self.pet.apply_settings(self.state.settings)
        self.sync_weather_lifecycle()
        self.persist()
        self.refresh_life()

    def reset_position(self) -> None:
        self.pet.reset_position()
        pt = self.pet.pos()
        self.store_position(pt.x(), pt.y())

    def desktop_context(self) -> dict:
        context = self.state.desktop_context()
        # The optional weather controller may later contribute verified
        # current categories; never infer a city or weather from the system.
        context["weather_tags"]=self.weather_tags()
        return context

    def weather_snapshot(self) -> dict:
        if self._weather_controller is None:
            return {"kind":"unknown","freshness":"unknown"}
        return self._weather_controller.view().as_dict()

    def weather_tags(self) -> tuple:
        weather=self.weather_snapshot()
        if weather.get("freshness")!="fresh":
            return ()
        primary=weather.get("kind")
        tags=[primary] if primary in ("clear","partly_cloudy","overcast","fog","drizzle","rain","snow","thunder") else []
        # During a strong storm/heavy rain, give that primary scene the
        # opportunity rather than piling temperature/wind props onto it.
        if primary=="thunder" or (primary=="rain" and weather.get("intensity")=="heavy"):
            return tuple(tags)
        if weather.get("wind_band")=="windy":
            tags.append("wind")
        if weather.get("thermal") in ("hot","cold"):
            tags.append(weather["thermal"])
        return tuple(tags)

    @staticmethod
    def _weather_renderer(kind) -> str | None:
        return {"clear":"weather_sun","partly_cloudy":"weather_cloud","overcast":"weather_overcast",
                "fog":"weather_fog","drizzle":"weather_drizzle","rain":"weather_rain",
                "snow":"weather_snow","thunder":"weather_storm","wind":"weather_wind",
                "hot":"weather_hot","cold":"weather_cold"}.get(kind)

    @staticmethod
    def _weather_valid(tags) -> set[str]:
        from daily_life import CLIPS, normalize_weather
        normalized=normalize_weather(tags)
        return {clip for clip,spec in CLIPS.items() if spec.weather.intersection(normalized)}

    def sync_weather_lifecycle(self) -> None:
        if self._weather_controller is None or self._stopping:
            return
        paused=not self.pet.isVisible() or bool(self.state.settings.get("quiet"))
        if paused:
            self._weather_transition=None
        self._weather_controller.set_suspended(paused)

    def _weather_changed(self, _view=None) -> None:
        if self._stopping:
            return
        weather=self.weather_snapshot()
        tags=self.weather_tags()
        self.pet.update_weather_tags(tags)
        valid=self._weather_valid(tags)
        active=self.pet._episode_id
        if active and active.startswith("weather_") and active not in valid:
            self.pet.cancel_episode()
            self.pet._episode_director.suppress()
        garden=self.panels.get("garden")
        if garden is not None and garden.isVisible():
            garden.set_environment(weather)
        tid=weather.get("transition_id")
        if (weather.get("freshness")=="fresh" and isinstance(tid,str)
                and tid not in self._weather_transition_seen):
            self._weather_transition_seen=(self._weather_transition_seen+[tid])[-16:]
            renderer=self._weather_renderer(weather.get("kind"))
            if renderer in valid and self.pet.isVisible() and not self.state.settings.get("quiet"):
                self._weather_transition=(renderer,time.monotonic()+180.)
        if self._weather_transition is not None and self._weather_transition[0] not in valid:
            self._weather_transition=None

    def _offer_weather_transition(self) -> bool:
        pending=self._weather_transition
        if pending is None:return False
        renderer,deadline=pending
        valid=self._weather_valid(self.weather_tags())
        if (time.monotonic()>deadline or renderer not in valid or
                not self.state.settings.get("life_routine",True)):
            self._weather_transition=None
            return False
        if not self.pet.can_idle_comment():
            return False
        if len(self.pet._art.seat_clips.get("episode_"+renderer,()))<4:
            self._weather_transition=None
            return False
        # One confirmed weather change, one visual opportunity at a safe gap.
        # It is not a resource event or a command to interrupt the pet.
        self._weather_transition=None
        return self.pet.consider_episode(self.desktop_context(),
                     {"event":"ambient","animation":renderer,"weather_transition":True})

    def _chat_current_behavior(self, activity) -> str | None:
        """Return one currently rendered, actually active game behavior."""
        pet=self.pet
        if not pet.isVisible():
            return None
        # Do NOT expose any weather-renderer ID through share_state; that
        # would reveal weather even when the independent toggle is disabled.
        episode=pet._episode_id
        if isinstance(episode,str) and episode.startswith("weather_"):
            return None
        if pet.is_showing_meal():
            return "food_eat"
        if pet._clip and episode in _CHAT_IDLE_BEHAVIORS:
            return episode
        visitor=pet._visitor_layer
        if visitor.active() and visitor.species in _CHAT_VISITORS:
            return "visitor"
        if pet.is_sleeping():
            return "nap"
        if pet._wandering and pet._clip:
            return "wander"
        if not pet._clip:
            return None
        group=pet._art.seat_groups.get(pet._frame,"")
        if activity=="read" and group in {
            "episode_read_funny_enter","episode_read_funny_hold","episode_read_funny_exit",
        }:
            return "read_funny"
        if activity=="shop" and group in {
            "episode_shopwrap_enter","episode_shopwrap_hold","episode_shopwrap_exit",
        }:
            return "shopwrap"
        return None

    def _chat_garden(self) -> dict:
        """Read only live plant kind/stage; never read or copy player's names."""
        from garden_ecology import stage as ecology_stage
        has_flower=has_bloom=False
        sunflower_stage=None
        for pot in self.state.pots:
            if not isinstance(pot,dict):
                continue
            kind,stage=pot.get("kind"),pot.get("stage")
            if not isinstance(kind,str) or kind not in _CHAT_FLOWERS or type(stage) is not int or not 0<=stage<=3:
                continue
            has_flower=True
            has_bloom=has_bloom or stage==3
            if kind=="sunflower":
                sunflower_stage=max(sunflower_stage if sunflower_stage is not None else 0,stage)
        for cell in self.state.data["ecology"].get("cells",()):
            if not isinstance(cell,dict) or cell.get("type")!="flower":
                continue
            kind,progress=cell.get("item"),cell.get("progress")
            if (not isinstance(kind,str) or kind not in _CHAT_FLOWERS or type(progress) not in (int,float)
                    or not 0<=progress<=100):
                continue
            stage=ecology_stage(cell)
            has_flower=True
            has_bloom=has_bloom or stage==3
            if kind=="sunflower":
                sunflower_stage=max(sunflower_stage if sunflower_stage is not None else 0,stage)
        result={"has_flower":has_flower,"has_bloom":has_bloom}
        if sunflower_stage is not None:
            result["sunflower_stage"]=sunflower_stage
        return result

    def _chat_recent_events(self, now: datetime) -> list[dict]:
        """At most three typed events within six hours; strip dates and names."""
        ecology=self.state.data["ecology"]
        # Confirm flower/visitor memories are backed by actual game discoveries.
        known_flowers=set(self.state.data["blooms"]) | set(ecology.get("grown",()))
        known_visitors=set(ecology.get("visitors",{}))
        candidates=[]
        for row in self.daily.recent_memories():
            kind,value=row.get("kind"),row.get("value")
            if not isinstance(value,str):
                continue
            if kind=="flower":
                valid=value in _CHAT_FLOWERS and value in known_flowers
            elif kind=="visitor":
                valid=value in _CHAT_VISITORS and value in known_visitors
            else:
                continue
            if not valid:
                continue
            try:
                age=(now-datetime.fromisoformat(row.get("at",""))).total_seconds()
            except (TypeError,ValueError,OverflowError):
                continue
            if 0<=age<=_CHAT_RECENT_SECONDS:
                candidates.append((age,kind,value))
        mono=time.monotonic()
        for activity,recorded,_receipt in self._chat_recent_activities:
            age=mono-recorded
            if activity in _CHAT_ACTIVITIES and 0<=age<=_CHAT_RECENT_SECONDS:
                candidates.append((age,"activity",activity))
        result=[]
        seen=set()
        for _age,kind,value in sorted(candidates):
            if (kind,value) in seen:
                continue
            seen.add((kind,value))
            result.append({"kind":kind,"id":value})
            if len(result)>=3:
                break
        return result

    def chat_context(self) -> dict:
        # The ChatPanel applies independent state/weather consent plus a second
        # allowlist. This provider reads no other app, file, city or raw save.
        life=self.state.life
        job=life.get("activity")
        activity=job.get("id") if isinstance(job,dict) else None
        activity=activity if isinstance(activity,str) and activity in _CHAT_ACTIVITIES else None
        stock=life.get("foods",{})
        foods={k:stock[k] for k in _CHAT_FOODS if type(stock.get(k)) is int and 0<=stock[k]<=99}
        context={"activity":activity,"foods":foods,"garden":self._chat_garden()}
        fullness=life.get("fullness")
        if type(fullness) in (int,float) and 0<=fullness<=100:
            context["fullness"]=fullness
        now=self.daily.wall()
        day_phase=self.daily.phase(now)
        if day_phase in _CHAT_PHASES:
            context["day_phase"]=day_phase
        behavior=self._chat_current_behavior(activity)
        if behavior is not None:
            context["current_behavior"]=behavior
        events=self._chat_recent_events(now)
        if events:
            context["recent_game_events"]=events
        if self.state.settings.get("life_routine",True):
            habits=self.daily.habits(now)
            ranked=sorted(((habits.get(key,0.),key) for key in _CHAT_HABITS),reverse=True)
            # At least three valid habit increments (0.5 each), with a clear
            # lead. Do not call a single click a preference or export scores.
            if ranked[0][0]>=1.25 and ranked[0][0]-ranked[1][0]>=.25:
                context["habit"]=ranked[0][1]
        # Actual ephemeral in-game mood/toy only. The chat service still
        # applies independent share_state consent; never attach the journal.
        context.update(self.pet.social_public_context())
        if self._weather_controller is not None and self._weather_controller.enabled:
            view=self.weather_snapshot()
            if view.get("freshness")=="fresh":
                kind={"partly_cloudy":"cloudy","thunder":"thunderstorm"}.get(view.get("kind"),view.get("kind"))
                if kind in ("clear","cloudy","overcast","fog","drizzle","rain","snow","thunderstorm"):
                    weather={"fresh":True,"condition":kind}
                    for source,target,minimum,maximum in (
                        ("temperature_c","temperature",-100,100),("wind_kmh","wind",0,500),
                    ):
                        value=view.get(source)
                        if type(value) in (int,float) and minimum<=value<=maximum:
                            weather[target]=value
                    context["weather"]=weather
        return context

    def _chat_activity_identity(self) -> str | None:
        # New and restored activities carry a stable receipt ID so adjusting
        # wall-clock deadlines doesn't invalidate the same task's proposal.
        job = self.state.life.get("activity")
        if not isinstance(job, dict):
            return None
        return job.get("receipt_id") or f"activity:{job['id']}:{job['started_at']:.6f}"

    def chat_action(self, action: str, args: dict) -> dict:
        # Defense in depth: only the locally confirmed, typed game actions
        # accepted by the optional ChatPanel ever reach this mapping.
        if isinstance(args,dict):
            if action=="express" and set(args)=={"mood"} and args["mood"] in ("happy","curious","idle"):
                self.react(args["mood"],"",action="chat")
                return {"ok":True,"text":"她做了个小表情。"}
            if action=="feed_food" and set(args)=={"food_id"} and args["food_id"] in ("cookie","seed","cake"):
                return self.life_action("feed_food",args["food_id"])
            if action=="begin_activity" and set(args)=={"activity_id"} and args["activity_id"] in ("read","garden","nap","shop"):
                return self.life_action("begin_activity",args["activity_id"])
            if action=="cancel_activity" and not args:
                return self.life_action("cancel_activity")
        return {"ok":False,"text":"不支持这个游戏操作。"}

    def daily_ui_context(self) -> dict:
        context=self.daily.context()
        context["memories"]=self.daily.recent_memories()[-8:]
        if hasattr(self.daily,"recent_history"):
            context["history"]=self.daily.recent_history()[-8:]
        return context

    def daily_action(self, method: str) -> bool:
        if method == "reset_habits":
            return self.daily.reset_habits()
        if method == "clear_memories" and self.daily.clear_memories():
            self._chat_recent_activities.clear()
            return True
        return False

    def _journal_event(self,kind,item,event_id,*,when=None):
        if self.journal.record(kind,item,event_id,when=when):
            panel=getattr(self,"panels",{}).get("journal")
            if panel is not None and panel.isVisible():
                panel.refresh()

    def _drain_journal_outbox(self):
        changed = False
        # A damaged diary deliberately keeps its original bytes. Retry
        # committed receipts after it becomes available again.
        if self.journal.load_error or self.state.save_read_only:
            return
        for receipt in self.state.pending_journal():
            saved = self.journal.record(receipt["kind"], receipt["item"],
                                        receipt["id"], when=receipt["when"])
            if self.journal.last_error:
                break
            # Already seen, opted out, or outside retention is not a
            # storage error and must not be replayed indefinitely.
            self.state.acknowledge_journal(receipt["id"])
            changed = changed or saved
        panel = getattr(self, "panels", {}).get("journal")
        if changed and panel is not None and panel.isVisible():
            panel.refresh()

    def _social_completed(self,toy,token):
        if not isinstance(token,str) or token in self._social_completed_ids or toy not in ("ball","paper_butterfly"):
            return
        self._social_completed_ids.append(token)
        receipt=f"toy:{token}"
        if self.state.settings.get("life_routine",True):
            self.daily.record_social_play(toy,event_id=token)
            self.daily.record_player("play",event_id=receipt,remember=False)
            self.daily.record_fact("play",toy,event_id=receipt)
        self._journal_event("toy",toy,receipt)

    def _record_receipt(self,result:dict | None) -> None:
        if isinstance(result,dict):
            settled=result.get("settled_activity")
            if isinstance(settled,dict) and settled.get("event")=="activity_complete":
                self._record_receipt(settled)
        self._drain_journal_outbox()
        if not (result and self.pet.isVisible()):
            return
        if result.get("event")=="activity_complete" and result.get("ok") is True:
            activity,receipt=result.get("activity_id"),result.get("receipt_id")
            if (isinstance(activity,str) and activity in _CHAT_ACTIVITIES
                    and isinstance(receipt,str) and receipt
                    and not any(item[2]==receipt for item in self._chat_recent_activities)):
                self._chat_recent_activities.append((activity,time.monotonic(),receipt))
        if not self.state.settings.get("life_routine",True):
            return
        if result.get("event") in {"feed","auto_eat"} and result.get("ok") and result.get("food_id"):
            self.daily.record_fact("food",result["food_id"],event_id=result.get("receipt_id"))
        elif result.get("event")=="activity_complete" and result.get("ok") and result.get("activity_id"):
            self.daily.record_fact("activity",result["activity_id"],event_id=result.get("receipt_id"))

    def sync_pet_life(self) -> None:
        self.pet.update_life(self.state.life, self.state.settings)
        context = self.desktop_context()
        known=set(context.get("flower_discovered",()))
        if self.pet.isVisible():
            for newly in sorted(known-self._observed_flowers):
                receipt=f"flower-discovered:{newly}"
                if self.state.settings.get("life_routine",True):
                    self.daily.record_fact("flower",newly,event_id=receipt)
                self._journal_event("flower",newly,receipt)
        self._observed_flowers=known
        context.setdefault("discovered_ids", tuple(self.state.data.get("ecology", {}).get("visitors", ())))
        settings = self.state.settings
        allowed = (self.pet.isVisible() and settings.get("life_visitors", True)
                   and not settings.get("quiet", False) and self.state.life.get("activity") is None)
        # Only already-discovered, still-eligible flower garden visitors can
        # visit the desktop. The pet owns cadence and all playback timing.
        ids = list(context.get("visitors", ())) if allowed else []
        self.pet.update_ecology(ids, context)

    def react(self, animation: str, text: str, *, action: str | None = None, receipt: dict | None = None) -> None:
        self.sync_pet_life()
        if self.pet.isVisible():
            self.pet.react(animation, text, action=action,receipt=receipt)
            self.state.sync_sleeping(self.pet.is_sleeping())

    def refresh_life(self, result: dict | None = None) -> None:
        self.sync_pet_life()
        notable = result is not None and result.get("event") and result.get("event") not in {"ambient", "activity_progress"}
        if notable:
            self.last_life_result = result
        panel = self.panels.get("life")
        if panel is not None and panel.isVisible():
            panel.refresh()
            if notable:
                panel.receive_result(result)
        garden = self.panels.get("garden")
        if garden is not None and garden.isVisible():
            garden.set_environment(self.weather_snapshot())
            signature = garden_refresh_signature(self.state.data)
            if signature != self._garden_sign:
                self.refresh_visible_garden(garden, signature)
        if self.tray is not None:
            from life import activity_brief
            self.tray.setToolTip("Sundot · " + activity_brief(self.state.life))
        if self.menu.isVisible():
            self.sync_menu()

    def refresh_visible_garden(self, garden, signature: str) -> None:
        # Preserve the selected tab and scroll positions while new discoveries
        # replace only their collection cards. This method is purely visual.
        bars = [(bar, bar.value()) for area in garden.findChildren(QScrollArea)
                for bar in (area.verticalScrollBar(), area.horizontalScrollBar())]
        garden.refresh()
        self._garden_sign = signature

        def restore_scroll():
            if not garden.isVisible():
                return
            for bar, value in bars:
                try:
                    bar.setValue(min(value, bar.maximum()))
                except RuntimeError:
                    pass

        restore_scroll()
        QTimer.singleShot(0, restore_scroll)

    def show_reaction(self, result: dict, *, action: str | None = None) -> None:
        self._record_receipt(result)
        self.react(result.get("animation", "idle"), result.get("text", ""), action=action,receipt=result)
        self.refresh_life(result)

    def life_action(self, method: str, *args) -> dict:
        # Fixed local actions only; no execution of arbitrary commands.
        if method not in {"buy_food", "feed_food", "begin_activity", "cancel_activity",
                          "buy_wearable", "equip_wearable", "buy_decor"}:
            raise ValueError(method)
        self.state.sync_sleeping(self.pet.is_sleeping())
        result = getattr(self.state, method)(*args)
        if (method=="begin_activity" and args and result.get("ok")
                and self.state.settings.get("life_routine",True)):
            self.daily.record_player(args[0])
        self.show_reaction(result, action="feed" if method == "feed_food" and result.get("ok") else None)
        return result

    def tick_life(self) -> None:
        visible = self.pet.isVisible()
        self.sync_weather_lifecycle()
        self.sync_scene_blocker()
        self.state.sync_sleeping(self.pet.is_sleeping())
        result = self.state.life_tick(online=visible,economy_allowed=self.pet.can_self_care())
        self._record_receipt(result)
        self.refresh_life(result)
        if not visible:
            return
        event = result.get("event") if result else None
        if event == "life_save_failed":
            return # warning is shown in the menu/life panel; no success animation
        if event and event not in {"ambient", "activity_progress"}:
            # The state has already settled the real action. Queue the visual
            # receipt independently of optional desktop vignettes.
            self.pet.ambient_react(result.get("animation", "idle"), result.get("text", ""),
                                   meaningful=True,receipt=result)
        elif event == "activity_progress":
            self.pet.ambient_react(result.get("animation", "idle"), result.get("text", ""))
        elif self._offer_weather_transition():
            pass
        elif event == "ambient":
            self._ambient_visits += 1
            animation = result.get("animation", "idle")
            # A nap preference influences the sleeping policy, but the old
            # ambient text hint is never an order to go to sleep immediately.
            # The occasional remark likewise never interrupts a vignette.
            remark = self._ambient_visits % 4 == 0 and animation in {"sit", "wave", "happy"}
            if remark and self.pet.can_idle_comment():
                self.pet.ambient_react(animation, result.get("text", ""))
            elif animation == "sleep" and self.state.settings.get("life_preference") == "nap":
                self.pet.consider_episode(self.desktop_context())
            else:
                self.pet.consider_episode(self.desktop_context(), result)
        else:
            self.pet.consider_episode(self.desktop_context())
        self.state.sync_sleeping(self.pet.is_sleeping())

    def open_life_tab(self, index: int) -> None:
        self.open_panel("life")
        self.panels["life"].show_tab(index)

    def perform_action(self, action: str) -> None:
        # Idle transitions already convey the intended new pose. Other actions
        # should see the rendered pose, including after hidden/ambient changes.
        if action not in {"idle_sleep", "wake"}:
            self.state.sync_sleeping(self.pet.is_sleeping())
        if self.state.settings.get("life_routine",True) and action!="idle_sleep" and not self.pet._ambient_callback:
            # The lower-body action is a touch even with social scenes off.
            # Only _social_completed can record a real shared toy session.
            self.daily.record_player("pet")
            if action in ("pat","ears","tail","play"):
                self.daily.record_fact("pet", "body" if action=="play" else action)
        if action=="nap_touch":
            self.show_reaction({"animation":"sleep","text":""},action=action)
        else:
            self.show_reaction(self.state.interact(action), action=action)

    def award(self, game: str, result: dict) -> None:
        if self.state.settings.get("life_routine",True):
            self.daily.record_player("play")
        self.show_reaction(self.state.award_game(game, result))

    def open_panel(self, key: str) -> None:
        panel = self.panels.get(key)
        if panel is None:
            if key == "life":
                from life import LifeWindow
                panel = LifeWindow(self.state, self.assets, self.life_action, self.change_setting,
                                   daily_context=self.daily_ui_context,on_daily_action=self.daily_action)
                if self.last_life_result:
                    panel.receive_result(self.last_life_result)
            elif key == "garden":
                from garden import GardenWindow
                panel = GardenWindow(self.state, self.react, self.open_panel,
                                     visual_settings_path=self.data_root/"garden-visual.json")
                if hasattr(panel, "set_catch_available"):
                    from importlib.util import find_spec
                    panel.set_catch_available(find_spec("catchgame") is not None)
                if hasattr(panel, "set_bouquet_available"):
                    panel.set_bouquet_available(find_spec("bouquet") is not None)
            elif key == "journal":
                from journal_panel import JournalPanel
                panel=JournalPanel(self.journal)
            elif key == "weather":
                from weather_panel import WeatherPanel
                panel=WeatherPanel(self._weather_controller)
            elif key == "chat":
                from chat_panel import ChatPanel
                panel=ChatPanel(context_provider=self.chat_context,action_handler=self.chat_action,
                                data_root=self.data_root,activity_identity=self._chat_activity_identity)
            elif key == "path":
                from pathgame import PathGameWindow
                panel = PathGameWindow(
                    lambda result: self.award("path", result),
                    history_path=self.data_root / "path_history.json",
                )
            elif key == "catch":
                from catchgame import CatchGameWindow
                panel = CatchGameWindow(
                    lambda result: self.award("catch", result),
                    history_path=self.data_root / "catch_history.json",
                )
            elif key == "bouquet":
                from importlib.util import find_spec
                if find_spec("bouquet") is None:
                    return
                from bouquet import BouquetWindow
                panel = BouquetWindow(
                    lambda result: self.award("bouquet", result),
                    history_path=self.data_root / "bouquet_history.json",
                )
            else:
                return
            panel.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
            panel.setWindowIcon(self.icon)
            self.panels[key] = panel
            panel.installEventFilter(self)
        if key in {"garden", "life"}:
            if key=="garden" and self.state.settings.get("life_routine",True):
                self.daily.record_player("garden")
            panel.refresh()
            if key == "garden":
                panel.set_environment(self.weather_snapshot())
                self._garden_sign = garden_refresh_signature(self.state.data)
            if key == "life" and self.last_life_result:
                panel.receive_result(self.last_life_result)
        self.pet.set_scene_blocked(True)
        if panel.isMinimized():
            panel.showNormal()
        else:
            panel.show()
        # Panels only get focus if explicitly opened by the player.
        panel.raise_()
        panel.activateWindow()

    def shutdown(self) -> None:
        if self._stopping:
            return
        self._stopping = True
        self._panel_scene_timer.stop()
        self.life_timer.stop()
        if self._weather_controller is not None:
            self._weather_controller.close()
        chat=self.panels.get("chat")
        if chat is not None:
            chat.shutdown()
        try:
            self.state.life_tick(online=False)
            self._drain_journal_outbox()
            self.persist()
        except OSError:
            LOG.exception("Could not save on exit.")
        for panel in list(self.panels.values()):
            panel.close()
        if self.tray is not None:
            self.tray.hide()
        self.menu.hide()
        self.pet.close()


def setup_logging(data_root: Path) -> None:
    LOG.setLevel(logging.WARNING)
    LOG.propagate = False
    if not LOG.handlers:
        handler = RotatingFileHandler(
            data_root / "sundot.log", maxBytes=160_000, backupCount=1,
            encoding="utf-8", delay=True,
        )
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        LOG.addHandler(handler)

    def report(kind, error, trace):
        LOG.error("Unhandled application error", exc_info=(kind, error, trace))

    sys.excepthook = report


def smoke_test(app: QApplication, data_root: Path) -> int:
    """Exercise the real entry point and all windows with an isolated save."""
    setup_logging(data_root)
    controller = SundotApp(app, data_root, use_tray=False)

    def exercise():
        try:
            assert controller.pet.isVisible(), "the pet did not start"
            assert not controller.panels, "a panel was opened without a request"
            assert set(controller.pet.social_available()) == {"ball", "paper_butterfly"}, "missing full toy artwork in release"
            assert controller.journal.path == data_root / "daily-journal.json", "wrong journal data root"
            controller.perform_action("pat")
            controller.perform_action("feed")
            controller.change_setting("quiet", True)
            controller.change_setting("size", 0.75)
            controller.reset_position()
            controller.toggle_pet()
            assert not controller.pet.isVisible()
            controller.toggle_pet()
            assert controller.pet.isVisible()
            from importlib.util import find_spec
            panels = ("life", "garden", "path", "catch", "chat", "journal") + (("bouquet",) if find_spec("bouquet") is not None else ())
            prior = controller.state.life["foods"]["cookie"]
            assert controller.life_action("buy_food", "cookie", 1)["ok"]
            assert controller.state.life["foods"]["cookie"] == prior + 1
            assert controller.life_action("begin_activity", "read")["ok"]
            assert controller.life_action("cancel_activity")["ok"]
            assert controller.life_action("buy_wearable","leaf_pin")["ok"]
            for key in panels:
                controller.open_panel(key)
                panel = controller.panels[key]
                assert panel.isVisible(), f"{key} panel did not show"
                if key == "chat":
                    # Verify frozen chat/optional memory modules import and open;
                    # no credentials, API request, or real player data involved.
                    assert panel._memory.path == data_root / "chat-memory.json"
                    assert not panel._memory.enabled and not panel.active
                    assert not panel._memory.path.exists()
                    from chat_memory_panel import MemoryPanel
                    memory_panel = MemoryPanel(panel._memory, panel)
                    memory_panel.show()
                    assert memory_panel.isVisible()
                    memory_panel.close()
                    assert not panel._memory.path.exists()
                panel.close()
                assert controller.pet.isVisible(), "closing a panel hid the pet"
            assert controller.persist(), "save failed"
            from state import GameState
            reloaded = GameState(data_root / "save.json")
            assert reloaded.settings.get("quiet") is True, "quiet not persisted"
            assert reloaded.settings.get("size") == 0.75, "size not persisted"
            assert reloaded.settings.get("position") is not None, "position not persisted"
            assert reloaded.life["equipped"] == "leaf_pin", "wearable not persisted"
        except Exception:
            LOG.exception("Smoke test failed.")
            import traceback
            if sys.stderr is not None:
                traceback.print_exc()
            app.exit(1)
            return
        if sys.stdout is not None:
            print("Sundot smoke test passed.")
        app.exit(0)

    QTimer.singleShot(120, exercise)
    return app.exec()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sundot · 小小向日葵庭院")
    parser.add_argument("--smoke-test", action="store_true", help=argparse.SUPPRESS)
    options = parser.parse_args(argv)
    app = QApplication([APP_NAME])
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName("Sundot · 小小向日葵庭院")
    app.setQuitOnLastWindowClosed(False)
    root = installation_root()
    if options.smoke_test:
        with TemporaryDirectory(prefix=".sundot-smoke-", dir=root) as path:
            # Close the test logger before TemporaryDirectory cleans up on Windows.
            try:
                return smoke_test(app, Path(path))
            finally:
                for handler in LOG.handlers[:]:
                    handler.close()
                    LOG.removeHandler(handler)

    data_root = persistent_data_root(root, bool(getattr(sys, "frozen", False)))
    lock = None
    legacy_lock = None
    try:
        data_root.mkdir(exist_ok=True)
        lock = QLockFile(str(data_root / "sundot.lock"))
        lock.setStaleLockTime(0)
        if not lock.tryLock(0):
            if lock.error() == QLockFile.LockError.LockFailedError:
                QMessageBox.information(
                    None, APP_NAME, "新版 Sundot 已经在桌面上啦。也可以在系统托盘里找到她。"
                )
                return 0
            raise OSError("Could not create a local instance lock.")
        setup_logging(data_root)
        if data_root.name == "data_v2":
            # Prevent the in-place older binary from running while V2 uses
            # the migrated copy. Never copy its lock or rewrite its state.
            legacy = data_root.parent / "data"
            legacy.mkdir(exist_ok=True)
            legacy_lock = QLockFile(str(legacy / "sundot.lock"))
            legacy_lock.setStaleLockTime(0)
            if not legacy_lock.tryLock(0):
                if legacy_lock.error() == QLockFile.LockError.LockFailedError:
                    QMessageBox.information(None, APP_NAME, "旧版 Sundot 正在运行。请先在旧版托盘菜单中退出，再打开新版。旧版存档不会被修改。")
                    return 0
                raise OSError("Could not safely lock the V1 data directory.")
            migrate_legacy_save(legacy, data_root)
        controller = SundotApp(app, data_root)
        return app.exec()
    except Exception:
        LOG.exception("Could not start Sundot")
        QMessageBox.critical(None, APP_NAME, f"Sundot 没能启动。若已生成日志，请查看：\n{data_root / 'sundot.log'}")
        return 1
    finally:
        if legacy_lock is not None and legacy_lock.isLocked():
            legacy_lock.unlock()
        if lock is not None and lock.isLocked():
            lock.unlock()


if __name__ == "__main__":
    raise SystemExit(main())
