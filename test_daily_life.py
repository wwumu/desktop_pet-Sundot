"""Isolated deterministic tests for V4 daily policy; no real saves touched."""
import json
from datetime import date, datetime, timedelta
from pathlib import Path
import random
import tempfile
import unittest

from daily_life import (DailyPlan, DailyLife, CATALOG, CLIPS, DAILY_BEHAVIORS,
    WEATHER_BEHAVIORS, WEATHER_LINES, STAGE_A_CLIPS, normalize_weather, MAX_MEMORIES, MAX_HISTORY, MAX_DAYS)

class Clock:
    def __init__(self, t=None):
        self.t = t or datetime(2026, 12, 30, 10)
        self.m = 100.
    def wall(self):
        return self.t
    def clock(self):
        return self.m
    def advance(self, seconds):
        self.t += timedelta(seconds=seconds)
        self.m += seconds

class DailyTests(unittest.TestCase):
    def setUp(self):
        self.c = Clock()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "daily.json"
        self.d = self.reopen()

    def reopen(self):
        return DailyLife(self.path, wall=self.c.wall, clock=self.c.clock, rng=random.Random(23))

    def complete(self, spec):
        self.assertTrue(self.d.started(spec))
        self.c.advance(30)
        self.assertTrue(self.d.finished(spec))
        self.assertFalse(self.d.finished(spec))  # not a second completion

    def test_catalog_and_disabled_candidates(self):
        self.assertEqual(len(DAILY_BEHAVIORS), 56)
        self.assertEqual(len(WEATHER_BEHAVIORS), 33)
        self.assertEqual(len(WEATHER_LINES),22)
        self.assertTrue(all(len(v)==3 and k in CLIPS and CLIPS[k].weather for k,v in WEATHER_LINES.items()))
        self.assertEqual(len(CATALOG), len(CLIPS))
        self.assertEqual(len({x for s in WEATHER_BEHAVIORS for x in s.weather}), 11)
        allowed = {"read", "snack", "sleep", "visitor", "pat", "missing"}
        rows = self.d.eligible_behaviors(allowed, facts=("hungry","has_food","recent_visitor"))
        self.assertEqual([r.id for r in rows], ["D18"])
        self.assertEqual(self.d.choose(("read",)).clip, "read")
        self.assertIsNone(self.d.choose(("missing",)))
        self.assertNotIn("read_resume", STAGE_A_CLIPS)

    def test_random_anchors_order_and_ranges(self):
        seen = set()
        naps = set()
        for i in range(60):
            p = DailyPlan.for_day(date(2027,1,1)+timedelta(days=i), "deterministic")
            self.assertTrue(420 <= p.wake <= 570)
            self.assertTrue(695 <= p.lunch <= 790)
            self.assertTrue(p.dusk + 30 <= p.dinner <= 1200)
            self.assertTrue(p.dinner + 40 <= p.tidy <= p.sleep - 25)
            self.assertTrue(1320 <= p.sleep <= 1470)
            if p.nap is not None:
                self.assertTrue(p.lunch + 45 <= p.nap <= 915)
            naps.add(p.nap is not None)
            self.assertIn(p.rare_limit, (0,1,2))
            seen.add((p.wake,p.lunch,p.sleep,p.interests))
        self.assertEqual(naps, {False,True})
        self.assertGreater(len(seen), 50)

    def test_day_boundary_restart_and_rest(self):
        p = self.d.plan()
        self.assertEqual(p, self.reopen().plan())
        self.assertEqual(p, self.d.plan(datetime(2026,12,31,3,59)))
        self.assertNotEqual(p.day, self.d.plan(datetime(2026,12,31,4)).day)
        self.assertTrue(self.d.should_rest(datetime(2026,12,30,5)))
        self.assertFalse(self.d.should_rest(datetime(2026,12,30,11)))
        self.assertEqual(self.d.phase(datetime(2026,12,30,18)), "dusk")

    def test_soft_meal_dusk_anchors_and_activity_receipt(self):
        plan=self.d.plan()
        origin=datetime.combine(plan.day, datetime.min.time())
        for k in ("lunch","dinner"):
            center=getattr(plan,k)
            for offset in (-35,0,35):
                self.assertEqual(self.d.meal_window(origin+timedelta(minutes=center+offset)),k)
            self.assertEqual(self.d.meal_window(origin+timedelta(minutes=center+36)),"")
        at=origin+timedelta(minutes=plan.dusk)
        self.assertTrue(self.d.dusk_window(at))
        self.assertFalse(self.d.dusk_window(at+timedelta(minutes=46)))
        same_phase = next(origin+timedelta(minutes=m) for m in range(840,1210)
                          if self.d.phase(origin+timedelta(minutes=m))==self.d.phase(at)
                          and abs(m-plan.dusk)>45)
        class Spy:
            def __init__(self): self.calls=[]
            def choices(self,population,weights,k):
                self.calls.append(dict(zip(population,weights)))
                return [population[0]]
        self.d.rng=Spy()
        self.d.choose(("read","garden","observe"),facts=("sunflower_bloomed",),at=at)
        in_weights=self.d.rng.calls[0]
        self.d.rng=Spy()
        self.d.choose(("read","garden","observe"),facts=("sunflower_bloomed",),at=same_phase)
        out_weights=self.d.rng.calls[0]
        self.assertAlmostEqual(in_weights["garden"]/out_weights["garden"],1.35)
        self.assertFalse(self.d.record_fact("activity","invalid"))
        self.assertTrue(self.d.record_fact("activity","garden",event_id="real-completion"))
        self.assertFalse(self.d.record_fact("activity","garden",event_id="real-completion"))
        self.assertIn("after_activity",self.d.facts())
        self.assertIsNotNone(self.d.choose(("cushion",)))
        self.assertFalse(self.d.recent_memories())
        self.assertNotIn("after_activity",self.reopen().facts())
        self.c.advance(181)
        self.assertNotIn("after_activity",self.d.facts())

    def test_factual_availability(self):
        self.assertIsNone(self.d.choose(("garden",)))
        self.assertIsNone(self.d.choose(("garden",), facts=("flower_present",)))
        self.assertIsNone(self.d.choose(("garden",), facts=("flower_present","flower_bloomed")))
        self.assertEqual(self.d.choose(("garden",), facts=("flower_present","sunflower_bloomed")).id, "G35")
        self.assertIsNone(self.d.choose(("read_resume",)))
        self.assertTrue(self.d.record_fact("bookmark","on",event_id="shown bookmark"))
        self.assertEqual(self.reopen().choose(("read_resume",)).id, "D19")
        self.d.record_fact("bookmark","clear")
        self.assertIsNone(self.d.choose(("read_resume",)))
        self.assertIsNone(self.d.choose(("read",), facts=("quiet",)))
        self.assertIsNone(self.d.choose(("snack","nap","pat","visitor"), facts=(
            "hungry","has_food","recent_visitor","real_sleep","user_interacting")))

    def test_weather_hard_filter_and_primary_priority(self):
        clips = ("weather_sun","weather_cloud","weather_rain","weather_storm","weather_wind")
        self.assertIsNone(self.d.choose(clips, weather=()))
        rows = self.d.eligible_behaviors(clips, weather=("sun","thunder","windy"))
        self.assertEqual({r.clip for r in rows}, {"weather_storm","weather_wind"})
        self.assertEqual(normalize_weather(("rain","cloud","hot","cold")), frozenset({"rain"}))
        self.assertEqual(self.d.choose(("weather_rain",),weather=("rain",)).id, "W13")
        self.assertIsNone(self.d.choose(("weather_sun",),weather=("sun",),at=datetime(2026,12,30,22)))
        self.assertIsNone(self.d.choose(("weather_sun_seeds",),weather=("rain",)))

    def test_weather_speech_requires_matching_active_event_and_is_low_frequency(self):
        self.d.rng = random.Random(1)
        rain = CLIPS["weather_rain"]
        self.assertEqual(self.d.weather_line(rain, ("rain",)), "")  # not started
        self.assertTrue(self.d.started(rain))
        self.assertEqual(self.d.weather_line(rain, ()), "")  # expired/off
        self.assertEqual(self.d.weather_line(rain, ("rain",)), "")  # no retry dice
        self.d.cancel(rain)
        self.assertTrue(self.d.started(rain))
        line = self.d.weather_line(rain, ("rain",))
        self.assertTrue(line)
        self.assertEqual(self.d.weather_line(rain, ("rain",)), "")
        self.assertTrue(self.d.finished(rain))
        d = self.reopen()
        d.rng = random.Random(1)
        self.c.advance(600)
        self.assertTrue(d.started(rain))
        self.assertEqual(d.weather_line(rain, ("rain",)), "")  # same day persisted
        d.cancel(rain)
        variant = CLIPS["weather_rain_towel"]
        self.assertTrue(d.started(variant))
        self.assertEqual(d.weather_line(variant, ("rain",)), "") # shared weather-type allowance
        d.cancel(variant)
        cloud = CLIPS["weather_cloud"]
        self.assertTrue(d.started(cloud))
        self.assertTrue(d.weather_line(cloud, ("cloud",)))
        d.cancel(cloud)
        self.assertTrue(d.started(CLIPS["weather_wind"]))
        self.assertEqual(d.weather_line(CLIPS["weather_wind"], ("windy",)), "")  # global cooldown
        d.cancel()

    def test_actual_start_cancel_resume_and_restart_cooldown(self):
        before = self.path.read_bytes()
        read = self.d.choose(("read",))
        self.assertEqual(before, self.path.read_bytes())  # offer is pure
        self.assertTrue(self.d.started(read))
        self.assertIsNone(self.d.choose(("stretch",)))  # one actor, no overlap
        self.assertTrue(self.d.cancel(read))
        self.assertEqual(before, self.path.read_bytes())
        self.assertFalse(self.d.finished(read))
        self.assertIsNone(self.d.choose(("read",)))  # transient cooldown
        self.complete(read)  # verified semantic resume bypasses choose
        self.assertEqual(len(self.d.recent_history()),1)
        self.assertNotIn("bookmarked", self.d.facts())
        restored = self.reopen()
        self.assertEqual(restored.recent_history(), self.d.recent_history())
        self.assertIsNone(restored.choose(("read",)))  # across restart
        self.c.advance(600)
        self.assertEqual(restored.choose(("read",)).clip,"read")

    def test_ritual_soft_window_only_and_backdated_no_replay(self):
        self.assertIsNone(self.d.choose(("yawn",)))
        p = self.d.plan()
        self.c.t = datetime.combine(p.day, datetime.min.time())+timedelta(minutes=p.tidy+2)
        rule = self.d.choose(("yawn",))
        self.assertIsNotNone(rule)
        self.complete(rule)
        self.c.advance(1800)
        self.assertIsNone(self.reopen().choose(("yawn",)))
        old = self.c.t
        future = p.day + timedelta(days=1)
        future_plan = self.d.plan(datetime.combine(future,datetime.min.time())+timedelta(hours=12))
        self.c.t = datetime.combine(future,datetime.min.time())+timedelta(minutes=future_plan.tidy+2)
        self.complete(self.d.choose(("yawn",)))
        self.c.t = old
        self.assertIsNone(self.reopen().choose(("yawn",)))

    def test_rare_limit_and_real_diary_gate(self):
        # Find a day on which exactly one rare scene may actually complete.
        while self.d.plan().rare_limit != 1:
            self.c.t += timedelta(days=1)
        self.assertIsNone(self.d.choose(("diary",)))
        self.d.record_fact("visitor","bee",event_id="actual-guest")
        self.assertEqual(self.d.choose(("diary",)).id,"D23")
        self.complete(self.d.choose(("diary",)))
        self.assertIsNone(self.d.choose(("fold_paper","roly_poly","diary")))
        self.assertEqual(self.d.context()["rare_left"],0)
        self.assertEqual(self.reopen().context()["rare_left"],0)
        self.c.t += timedelta(days=1)
        self.assertEqual(self.reopen().context()["rare_left"],self.d.plan().rare_limit)

    def test_memory_and_habit_from_actual_events_only(self):
        self.assertTrue(self.d.record_fact("visitor", "bee", event_id="visitor1"))
        self.assertFalse(self.d.record_fact("visitor", "bee", event_id="visitor1"))
        self.assertFalse(self.d.record_fact("visitor", "current private location and chat text"))
        self.assertIn("recent_visitor",self.d.facts())
        self.assertNotIn("recent_visitor",self.reopen().facts())
        self.c.advance(301)
        self.assertNotIn("recent_visitor", self.d.facts())
        self.assertTrue(self.d.record_player("read",event_id="explicit-choice-1"))
        for _ in range(20):
            self.d.record_player("read")
        self.assertEqual(self.d.habits()["read"], .5)
        self.c.advance(301)
        self.d.record_player("read")
        self.assertAlmostEqual(self.d.habits()["read"],1.,places=2)
        self.c.advance(86400*3)
        self.assertLess(self.d.habits()["read"], .6)
        before = self.d.recent_memories()
        self.d.reset_habits()
        self.assertEqual(self.d.habits()["read"],0.)
        self.assertEqual(before,self.d.recent_memories())
        self.complete(self.d.choose(("read",)))
        self.assertTrue(self.d.recent_history())
        self.d.clear_memories()
        self.assertFalse(self.reopen().recent_memories())
        self.assertFalse(self.reopen().recent_history())

    def test_bounded_atomic_sidecar_bad_schema_and_repair(self):
        for i in range(45):
            self.c.advance(86400)
            self.d.record_fact("flower", "sunflower",event_id=f"bloom-{i}")
            self.complete(self.d.choose(("read",)))
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertLessEqual(len(raw["days"]), MAX_DAYS)
        self.assertLessEqual(len(raw["memories"]),MAX_MEMORIES)
        self.assertLessEqual(len(raw["history"]),MAX_HISTORY)
        self.assertEqual(list(Path(self.tmp.name).glob(".daily-life-*.tmp")),[])
        future = b'{"schema":999,"keep":true}'
        self.path.write_bytes(future)
        newer = self.reopen()
        newer.record_player("read")
        self.assertEqual(self.path.read_bytes(),future)
        self.path.write_bytes(b"{garbage")
        repaired = self.reopen()
        self.assertIsNotNone(repaired.last_save_error)
        repaired.record_fact("visitor","bee")
        self.assertTrue(json.loads(self.path.read_text(encoding="utf-8"))["memories"])

if __name__ == "__main__":
    unittest.main()
