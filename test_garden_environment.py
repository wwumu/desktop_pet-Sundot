"""V4 garden view tests: isolated state and deterministic weather, no provider."""
from __future__ import annotations

import copy
from datetime import datetime
from pathlib import Path
import tempfile
import unittest

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication
from garden import GardenWindow
from garden_environment import VisualPreferences, environment
from garden_workshop import render_plot
import garden_ecology as eco
from state import GameState


def at(hour):
    return datetime(2026, 1, 15, hour, 0)


def weather(kind, freshness="fresh", wind="calm", thermal="mild", intensity="moderate"):
    return {"kind":kind, "freshness":freshness, "wind_band":wind,
            "thermal":thermal, "intensity":intensity}


class EnvironmentTests(unittest.TestCase):
    def test_local_clock_and_freshness(self):
        follow=VisualPreferences(True)
        cases=[(4,"night"),(5,"dawn"),(7,"dawn"),(8,"day"),(16,"day"),
               (17,"evening"),(19,"evening"),(20,"night")]
        for hour,part in cases:
            with self.subTest(hour=hour):
                self.assertEqual(environment(follow,None,at(hour)).part,part)
        for f in ("stale","unknown",None):
            e=environment(follow,weather("rain",f),at(10))
            self.assertEqual(e.kind,"unknown")
            self.assertFalse(e.moving)
        e=environment(follow,weather("rain",wind="windy"),at(18))
        self.assertEqual((e.outdoor_theme(),e.kind,e.moving,e.indoor_moving),
                         ("evening","rain",True,True))
        e=environment(VisualPreferences(True,False),weather("snow"),at(3))
        self.assertFalse(e.moving)
        self.assertFalse(e.indoor_moving)
        e=environment(VisualPreferences(False,True),weather("snow"),at(3))
        self.assertFalse(e.follow)
        self.assertEqual(e.kind,"unknown")

    def test_settings_roundtrip(self):
        root=Path(__file__).resolve().parent/"_qa"
        root.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root) as d:
            path=Path(d)/"visual.json"
            self.assertEqual(VisualPreferences.load(path),VisualPreferences())
            prefs=VisualPreferences(True,False)
            self.assertTrue(prefs.save(path))
            self.assertEqual(VisualPreferences.load(path),prefs)
            path.write_text("{broken",encoding="utf8")
            self.assertEqual(VisualPreferences.load(path),VisualPreferences())


class ViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        cls.root=Path(__file__).resolve().parent/"_qa"
        cls.root.mkdir(exist_ok=True)

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=self.root)
        self.path=Path(self.temp.name)
        self.state=GameState(self.path/"state.json")
        self.window=GardenWindow(self.state,lambda *a:None,lambda *a:None,
                                 visual_settings_path=self.path/"visual.json")
        self.window.resize(715,810)

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()
        self.temp.cleanup()

    def test_visual_only_and_manual_lock(self):
        window=self.window
        canvas=window.workshop.canvas
        canvas.resize(600,450)
        before=copy.deepcopy(self.state.data)
        self.assertFalse(window.follow_environment.isChecked())
        self.assertFalse(window.animate_environment.isEnabled())
        rect=canvas._tile(6)
        window.set_environment(weather("rain"),at(22))
        self.assertEqual(canvas._environment.kind,"unknown")
        window.follow_environment.setChecked(True)
        self.assertTrue(window.animate_environment.isEnabled())
        self.assertEqual(canvas._environment.part,"night")
        self.assertEqual(canvas._environment.kind,"rain")
        self.assertEqual(canvas._tile(6),rect)
        self.assertEqual(canvas._index(QPointF(rect.center())),6)
        self.assertEqual(self.state.data,before)
        # User activation of even the same habitat locks the scene manually.
        window.workshop.theme.activated.emit(window.workshop.theme.currentIndex())
        self.assertFalse(window.follow_environment.isChecked())
        self.assertEqual(canvas._environment.kind,"unknown")
        self.assertEqual(self.state.data,before)
        self.assertFalse(VisualPreferences.load(self.path/"visual.json").follow)

    def test_visibility_and_capture(self):
        w=self.window
        w.follow_environment.setChecked(True)
        w.set_environment(weather("rain"),at(13))
        w.show()
        self.app.processEvents()
        self.assertTrue(w.scene._environment_timer.isActive())
        self.assertFalse(w.workshop.canvas._environment_timer.isActive())
        w.tabs.setCurrentWidget(w.workshop)
        self.app.processEvents()
        self.assertFalse(w.scene._environment_timer.isActive())
        self.assertTrue(w.workshop.canvas._environment_timer.isActive())
        w.workshop.tabs.setCurrentIndex(1)
        self.app.processEvents()
        self.assertFalse(w.workshop.canvas._environment_timer.isActive())
        w.workshop.tabs.setCurrentIndex(0)
        self.app.processEvents()
        self.assertTrue(w.workshop.canvas._environment_timer.isActive())
        w.animate_environment.setChecked(False)
        self.assertFalse(w.workshop.canvas._environment_timer.isActive())
        canvas=w.workshop.canvas
        before=copy.deepcopy(self.state.data)
        data=copy.deepcopy(canvas.data)
        blueprint=render_plot(canvas,data,"blueprint").toImage()
        rain=render_plot(canvas,data,"postcard").toImage()
        w.set_environment(weather("snow"),at(13))
        self.assertEqual(render_plot(canvas,data,"blueprint").toImage(),blueprint)
        snow=render_plot(canvas,data,"postcard").toImage()
        self.assertNotEqual(snow,rain)
        ok,info,path=w.workshop.save_postcard()
        self.assertTrue(ok,info)
        image=QImage(str(path))
        self.assertFalse(image.isNull())
        self.assertIn("虚拟景观", image.text("Description"))
        self.assertEqual(self.state.data,before)
        w.hide()
        self.app.processEvents()
        self.assertFalse(w.scene._environment_timer.isActive())
        self.assertFalse(canvas._environment_timer.isActive())


if __name__=="__main__":
    unittest.main()
