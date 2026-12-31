"""Real app-entry chat context boundary; isolated save/weather and no API sends."""
from __future__ import annotations

from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest

from main import SundotApp
from daily_life import CLIPS
from desktop_ecology import EpisodePlan
from chat_service import public_context
from test_weather_service import FakeTransport, PLACE, payload
from weather_service import WeatherController


class GameChatContextIntegration(unittest.TestCase):
    def test_game_only_time_behavior_events_and_explicit_consent(self):
        qt=QApplication.instance() or QApplication([])
        qt.setQuitOnLastWindowClosed(False)
        network=FakeTransport()
        weather_wall=[time.time()]
        weather_mono=[500.]
        with tempfile.TemporaryDirectory(prefix="v41-context-test-") as tmp:
            root=Path(tmp)/"data_v2"
            root.mkdir()
            def weather_controller(path,parent=None):
                return WeatherController(path,parent,transport=network,
                                         clock=lambda:weather_wall[0],
                                         monotonic=lambda:weather_mono[0],auto_timer=False)
            with patch("weather_service.WeatherController",side_effect=weather_controller):
                app=SundotApp(qt,root,use_tray=False)
            try:
                pet,state,w=app.pet,app.state,app._weather_controller
                app.life_timer.stop();pet._idle_timer.stop()
                app.first_visit=False
                local=[datetime(2026,12,30,15,30,0)]
                habit_clock=[1000.]
                app.daily.wall=lambda:local[0]
                app.daily.clock=lambda:habit_clock[0]
                def reset_visual():
                    pet._bubble.dismiss();pet._quick.dismiss()
                    pet.cancel_episode();pet._start_clip([])
                    pet._rest="sitting";pet._glance=None
                    pet._direct_until=0.;pet._settling_until=0.
                    pet._user_activity=time.monotonic()-20.
                    pet._ambient_pending=None;pet._ambient_events.clear();pet._ambient_timer.stop()
                def assert_no_private(snapshot):
                    serialized=json.dumps(snapshot,ensure_ascii=False,separators=(",",":"))
                    for forbidden in ("PRIVATE_FLOWER",str(root),"2026-12-30","15:30:00",
                                      "Example","Region","52.52437","receipt_id","private-note"):
                        self.assertNotIn(forbidden,serialized)
                    self.assertLess(len(serialized.encode("utf-8")),800)
                initial=app.chat_context()
                self.assertEqual(initial["day_phase"],"afternoon")
                self.assertEqual(initial["activity"],None)
                self.assertTrue(initial["garden"]["has_flower"])
                self.assertFalse(initial["garden"]["has_bloom"])
                self.assertEqual(initial["garden"]["sunflower_stage"],0)
                self.assertNotIn("weather",initial)
                self.assertNotIn("current_behavior",initial)
                self.assertNotIn("habit",initial)
                self.assertEqual(network.calls,[])
                self.assertEqual(public_context(initial,share_state=False,share_weather=False),{})

                # Genuine indoor planting/renaming/watering and discovered flower.
                state.plant(0,"sunflower")
                state.rename(0,"PRIVATE_FLOWER")
                for offset in (0,8,16):
                    with patch("state.time.time",return_value=weather_wall[0]+offset):
                        state.water(0)
                self.assertEqual(state.pots[0]["stage"],3)
                app.sync_pet_life()
                snap=app.chat_context()
                self.assertEqual(snap["garden"],{"has_flower":True,"has_bloom":True,"sunflower_stage":3})
                self.assertIn({"kind":"flower","id":"sunflower"},snap["recent_game_events"])
                assert_no_private(snap)

                # Real outdoor ecology advances and discovers a qualifying bee.
                state.life_tick(now=weather_wall[0]+150,online=False)
                app.sync_pet_life()
                self.assertIn("bee",pet._visitor_eligible)
                reset_visual()
                pet._visitor_layer.arrive("bee",.14)
                self.assertEqual(app.chat_context()["current_behavior"],"visitor")
                QTest.qWait(240)
                self.assertFalse(pet._visitor_layer.active())
                self.assertIn({"kind":"visitor","id":"bee"},app.chat_context()["recent_game_events"])

                # Controlled actual renderer entry/exit, not a fabricated fact.
                reset_visual()
                with patch.object(pet._episode_director,"offer",return_value=EpisodePlan("read",(2500,),CLIPS["read"])):
                    self.assertTrue(pet.consider_episode(app.desktop_context(),{"event":"ambient","animation":"read"}))
                self.assertEqual(app.chat_context()["current_behavior"],"read")
                pet.cancel_episode()
                self.assertNotIn("current_behavior",app.chat_context())

                # A real arranged activity yields a completion only after the
                # existing GameState clock settles it; repeated play doesn't
                # become a habit until at least three genuinely separated actions.
                for idx in range(3):
                    reset_visual()
                    self.assertTrue(app.life_action("begin_activity","read")["ok"])
                    self.assertEqual(app.chat_context()["activity"],"read")
                    if idx==0:
                        end=state.life["activity"]["ends_at"]
                        with patch("state.time.time",return_value=end+1):
                            app.tick_life()
                        self.assertIsNone(state.life["activity"])
                        self.assertIn({"kind":"activity","id":"read"},app.chat_context()["recent_game_events"])
                    else:
                        self.assertTrue(app.life_action("cancel_activity")["ok"])
                    if idx<2:
                        self.assertNotIn("habit",app.chat_context())
                    local[0]+=timedelta(minutes=6)
                    habit_clock[0]+=360.
                self.assertEqual(app.chat_context()["habit"],"read")

                # Hypothetical corrupt/unrelated history is discarded; only
                # known real discoveries and fresh typed records are included.
                actual=app.daily.recent_memories()
                polluted=actual+[
                    {"kind":"flower","value":"private-note","at":local[0].isoformat()},
                    {"kind":"player","value":"private-note","at":local[0].isoformat()},
                    {"kind":"visitor","value":"frog","at":local[0].isoformat()},
                    {"kind":"flower","value":"sunflower","at":(local[0]-timedelta(hours=7)).isoformat()},
                ]
                with patch.object(app.daily,"recent_memories",return_value=polluted):
                    snap=app.chat_context()
                    self.assertLessEqual(len(snap["recent_game_events"]),3)
                    self.assertNotIn({"kind":"visitor","id":"frog"},snap["recent_game_events"])
                    assert_no_private(snap)

                # Weather still requires explicit opt-in and genuine fresh
                # controller data; the state setting cannot leak a weather pose.
                self.assertTrue(w.search("PRIVATE_CITY"))
                network.answer({"results":[PLACE]})
                self.assertTrue(w.select_city(1))
                network.answer(payload(weather_wall[0],0,temp=23,wind=12))
                fresh=app.chat_context()
                self.assertEqual(fresh["weather"],{"fresh":True,"condition":"clear","temperature":23.,"wind":12.})
                reset_visual()
                with patch.object(pet._episode_director,"offer",
                                  return_value=EpisodePlan("weather_sun",(2500,),CLIPS["weather_sun"])):
                    self.assertTrue(pet.consider_episode(app.desktop_context(),{"event":"ambient","animation":"weather_sun"}))
                self.assertNotIn("current_behavior",app.chat_context())
                fresh=app.chat_context();assert_no_private(fresh)
                no_weather=public_context(fresh,share_state=True,share_weather=False)
                self.assertIn("本地时段",no_weather)
                self.assertNotIn("晴",json.dumps(no_weather,ensure_ascii=False))
                weather_only=public_context(fresh,share_state=False,share_weather=True)
                self.assertTrue(weather_only)
                self.assertNotIn("本地时段",weather_only)
                self.assertNotIn("庭院概况",weather_only)
                self.assertNotIn("近期游戏习惯",weather_only)
                self.assertEqual(public_context(fresh,share_state=False,share_weather=False),{})
                assert_no_private(no_weather);assert_no_private(weather_only)
                weather_wall[0]+=48*3600
                self.assertNotIn("weather",app.chat_context())
                w.disable()

                # The actual menu creates an inactive ChatPanel pointing at the
                # *same* existing data root, never a new build-specific save.
                from chat_panel import ChatPanel
                with patch("chat_panel.ChatPanel",wraps=ChatPanel) as constructor:
                    app.open_panel("chat")
                constructor.assert_called_once_with(context_provider=app.chat_context,
                                                    action_handler=app.chat_action,
                                                    data_root=root,
                                                    activity_identity=app._chat_activity_identity)
                panel=app.panels["chat"]
                self.assertIsInstance(panel,ChatPanel)
                self.assertFalse(panel.active)
                self.assertEqual(app.state.path,root/"save.json")
                self.assertEqual(app.daily.path,root/"daily-life.json")
                self.assertFalse((root/"chat-memory.json").exists())
                app.daily_action("clear_memories")
                self.assertNotIn("recent_game_events",app.chat_context())
                panel.close()
            finally:
                app.shutdown()
                try:
                    qt.aboutToQuit.disconnect(app.shutdown)
                except (RuntimeError,TypeError):
                    pass
                qt.processEvents()


if __name__=="__main__":
    unittest.main()
