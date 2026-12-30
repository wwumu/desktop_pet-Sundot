"""No private data or real network: deterministic weather and panel tests."""
from __future__ import annotations
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import json
from pathlib import Path
import tempfile
import unittest
from urllib.parse import parse_qs, urlsplit
from PySide6.QtWidgets import QApplication
from weather_service import (
    City, Conditions, WeatherController, WeatherView, allowed_url, parse_cities,
    search_url, weather_url, thermal_band, wind_band, WEATHER_FILE,
)
from weather_panel import WeatherPanel

PLACE = {"id": 1, "name": "Example", "admin1": "Region", "country": "Country",
         "country_code": "DE", "latitude": 52.52437, "longitude": 13.41053,
         "feature_code": "PPLC"}
PLACE2 = {**PLACE, "id": 2, "name": "Another", "latitude": 45.0}
def payload(now, code=0, temp=20, wind=12, precip=0):
    return {"current_units": {"temperature_2m": "°C", "wind_speed_10m": "km/h",
                             "precipitation": "mm", "time": "unixtime"},
            "current": {"time": now, "weather_code": code, "temperature_2m": temp,
                        "wind_speed_10m": wind, "precipitation": precip}}

class FakeTransport:
    def __init__(self):
        self.calls = []
    def get(self, url, done):
        item = {"url": url, "done": done, "cancelled": False}
        self.calls.append(item)
        return lambda: item.__setitem__("cancelled", True)
    def answer(self, data=None, error=None, *, index=-1):
        self.calls[index]["done"](data, error)

class Parsing(unittest.TestCase):
    def test_boundary_classifications_and_old_information(self):
        now = 1700000000.
        expected = {0:"clear", 1:"partly_cloudy", 2:"partly_cloudy", 3:"overcast",
                    45:"fog", 56:"drizzle", 65:"rain", 67:"rain", 77:"snow",
                    86:"snow", 95:"thunder", 97:"thunder", 99:"thunder", 200:"unknown"}
        for code, kind in expected.items():
            value = Conditions.from_response(payload(now, code), now)
            self.assertEqual(value.kind, kind)
            self.assertEqual(value.freshness(now), "unknown" if kind == "unknown" else "fresh")
        value = Conditions.from_response(payload(now-3601, 61), now)
        self.assertEqual(value.freshness(now), "stale")
        self.assertEqual(value.freshness(now+18000), "unknown")
        self.assertEqual(value.freshness(now-400), "unknown")
        self.assertEqual(thermal_band(28), "hot")
        self.assertEqual(thermal_band(27.2,"hot"), "hot")
        self.assertEqual(thermal_band(26.9,"hot"), "mild")
        self.assertEqual(wind_band(30), "windy")
        self.assertEqual(wind_band(29,"windy"), "windy")
        for bad in (True, float("nan"), 9999, None, "20"):
            with self.assertRaises(ValueError):
                Conditions.from_response(payload(now,temp=bad),now)
        with self.assertRaises(ValueError):
            Conditions.from_response(payload(now+901),now)
        p = payload(now)
        p["current_units"]["temperature_2m"] = "°F"
        with self.assertRaises(ValueError):
            Conditions.from_response(p,now)

    def test_cities_and_fixed_urls(self):
        cities = parse_cities({"results": [PLACE, PLACE, PLACE2, {**PLACE, "id": True},
                                           {**PLACE, "id":3, "latitude":930},
                                           {**PLACE,"id":4,"feature_code":"ADM1"}]})
        self.assertEqual([c.id for c in cities], [1, 2])
        self.assertEqual(cities[0].latitude,52.52)
        self.assertEqual(cities[0].label, "Example · Region · Country")
        values = parse_qs(urlsplit(weather_url(cities[0])).query)
        self.assertNotIn("apikey",values)
        self.assertNotIn("name",values)
        self.assertEqual(values["latitude"],["52.52"])
        self.assertEqual(values["longitude"],["13.41"])
        url = search_url("Example&admin=test?城市")
        self.assertTrue(allowed_url(url))
        self.assertEqual(parse_qs(urlsplit(url).query)["name"],["Example&admin=test?城市"])
        for bad_url in ("http://api.open-meteo.com/v1/forecast",
                        "https://api.open-meteo.com.evil.test/v1/forecast",
                        "https://someone@api.open-meteo.com/v1/forecast",
                        "https://api.open-meteo.com:444/v1/forecast",
                        "https://api.open-meteo.com/v1/forecast#extra",
                        "https://api.open-meteo.com/v1/other"):
            self.assertFalse(allowed_url(bad_url))

class Controller(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.now, self.mono = 1700000000., 500.
        self.tmp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.tmp.cleanup)
        self.net = FakeTransport()
        self.root = Path(self.tmp.name)
        self.c = self.make(self.net)

    def make(self, net):
        c = WeatherController(self.root, transport=net, clock=lambda:self.now,
                              monotonic=lambda:self.mono, auto_timer=False)
        self.addCleanup(c.close)
        return c

    def advance(self, seconds):
        self.now += seconds
        self.mono += seconds

    def select(self):
        self.assertTrue(self.c.search("Example"))
        self.net.answer({"results":[PLACE, PLACE2]})
        self.assertFalse(self.c.enabled)
        self.assertTrue(self.c.select_city(1))

    def test_explicit_activation_no_network_default_and_restart(self):
        self.c.tick()
        self.assertEqual(self.net.calls, [])
        self.assertFalse(self.c.select_city(1))
        self.assertEqual(self.net.calls, [])
        self.select()
        self.assertEqual(len(self.net.calls),2)
        self.assertEqual(self.c.view().freshness,"unknown")
        self.net.answer(payload(self.now, 0))
        view = self.c.view()
        self.assertEqual((view.kind,view.freshness),("clear","fresh"))
        self.assertEqual(view.as_dict()["primary"],"clear")
        self.assertIsNone(view.transition)
        saved = json.loads((self.root/WEATHER_FILE).read_text("utf-8"))
        self.assertEqual(saved["city"]["latitude"],52.52)
        self.assertNotIn("query",saved)
        self.c.close()
        newnet = FakeTransport()
        again = self.make(newnet)
        again.tick()
        self.assertEqual(newnet.calls,[])
        self.assertTrue(again.enabled)
        self.assertEqual(again.view().kind,"clear")
        self.advance(3601)
        again.tick()
        self.assertEqual(again.view().freshness,"stale")
        self.assertEqual(len(newnet.calls),1)
        self.advance(18000)
        self.assertEqual(again.view().freshness,"unknown")
        self.assertIsNone(again.view().temperature_c)

    def test_late_response_dropped_on_suspend_and_city_change(self):
        self.select()
        self.c.set_suspended(True)
        self.assertTrue(self.net.calls[-1]["cancelled"])
        self.net.answer(payload(self.now,71))
        self.assertEqual(self.c.view().kind,"unknown")
        self.c.tick()
        self.assertEqual(len(self.net.calls),2)
        self.c.set_suspended(False)
        self.assertEqual(len(self.net.calls),2)
        self.advance(301)
        self.c.tick()
        self.assertTrue(self.c.fetching)
        old_index = len(self.net.calls)-1
        self.assertTrue(self.c.search("Another"))
        self.net.answer({"results":[PLACE2]})
        self.assertTrue(self.c.select_city(2))
        self.net.answer(payload(self.now,71), index=old_index)
        self.assertIn("Another",self.c.view().city_label)
        self.assertEqual(self.c.view().kind,"unknown")
        self.advance(301)
        self.c.tick()
        self.net.answer(payload(self.now,0))
        self.assertIsNone(self.c.view().transition)
        self.c.disable(clear_city=True)
        self.assertFalse(self.c.enabled)
        self.assertEqual(self.c.view(),WeatherView())
        self.advance(20000)
        count=len(self.net.calls)
        self.c.tick()
        self.assertEqual(len(self.net.calls),count)

    def test_retry_and_refresh_limited_across_restart(self):
        self.select()
        self.net.answer(None,"rate_limit")
        self.assertFalse(self.c.refresh())
        self.advance(901)
        self.assertTrue(self.c.refresh())
        self.net.answer(None,"timeout")
        self.c.close()
        n=FakeTransport()
        again=self.make(n)
        again.tick()
        self.assertEqual(n.calls,[])
        self.assertFalse(again.refresh())
        self.advance(601)
        again.tick()
        self.assertEqual(len(n.calls),1)
        n.answer(payload(self.now,2))
        self.assertFalse(again.refresh())
        self.advance(300)
        self.assertTrue(again.refresh())

    def test_transition_needs_two_distinct_fresh_samples(self):
        self.select()
        self.net.answer(payload(self.now,0))
        self.advance(3600)
        self.c.tick()
        self.net.answer(payload(self.now,61))
        self.assertEqual(self.c.view().kind,"rain")
        self.assertIsNone(self.c.view().transition)
        self.advance(3600)
        self.c.tick()
        self.net.answer(payload(self.now,61))
        view=self.c.view()
        self.assertEqual(view.transition,("clear","rain"))
        self.assertTrue(view.transition_id)
        self.advance(901)
        self.assertIsNone(self.c.view().transition)
        self.c.set_suspended(True)
        self.c.set_suspended(False)
        self.advance(2700)
        self.c.tick()
        self.net.answer(payload(self.now,0))
        self.assertIsNone(self.c.view().transition)

    def test_suspended_blocks_automatic_but_allows_explicit_panel_actions(self):
        self.c.set_suspended(True)
        self.c.tick()
        self.assertEqual(self.net.calls, [])
        self.select()
        self.net.answer(payload(self.now, 61))
        self.assertEqual(self.c.view().kind, "rain")
        self.assertIsNone(self.c.view().transition)
        count = len(self.net.calls)
        self.advance(3700)
        self.c.tick()
        self.assertEqual(len(self.net.calls), count)
        self.assertTrue(self.c.refresh())
        self.net.answer(payload(self.now, 0))
        self.assertEqual(self.c.view().kind, "clear")
        self.assertIsNone(self.c.view().transition)
        self.c.set_suspended(False)
        self.assertIsNone(self.c.view().transition)

    def test_corrupt_or_large_sidecar_safe_and_panel_opt_in(self):
        (self.root/WEATHER_FILE).write_text("x"*25000,encoding="utf-8")
        n=FakeTransport()
        c=self.make(n)
        c.tick()
        self.assertFalse(c.enabled)
        self.assertEqual(n.calls,[])
        panel=WeatherPanel(c)
        self.addCleanup(panel.close)
        panel.show()
        self.app.processEvents()
        self.assertFalse(panel.use_button.isEnabled())
        self.assertEqual(n.calls,[])
        panel.query.setText("Example")
        panel.search_button.click()
        self.assertEqual(len(n.calls),1)
        n.answer({"results":[PLACE,PLACE2]})
        self.assertFalse(c.enabled)
        self.assertFalse(panel.use_button.isEnabled())
        panel.candidate_list.setCurrentRow(1)
        self.assertTrue(panel.use_button.isEnabled())
        panel.use_button.click()
        self.assertEqual(c.city.id,2)
        n.answer(payload(self.now,77))
        self.assertIn("Another",panel.summary.text())
        self.assertIn("雪",panel.summary.text())
        self.advance(3601)
        c.tick()
        self.assertIn("过期",panel.detail.text())
        panel.disable_button.click()
        self.assertFalse(c.enabled)
        self.assertIn("未启用",panel.summary.text())
        self.assertTrue(n.calls[-1]["cancelled"])

if __name__ == "__main__":
    unittest.main()
