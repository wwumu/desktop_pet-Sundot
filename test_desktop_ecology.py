"""Deterministic tests of V3's visual-only desktop vignette policy."""
import random
import unittest
from unittest.mock import Mock

from desktop_ecology import (EpisodeDirector, EpisodePlan, NapRhythm, SPECS,
                             available_episodes, compose_episode, nap_profile, visitor_phase)


class DeskEpisodes(unittest.TestCase):
    def setUp(self):
        self.now = 100.
        self.d = EpisodeDirector(clock=lambda: self.now, rng=random.Random(4))
        self.available = tuple(SPECS)

    def offer(self, **kw):
        args = dict(eligible=True, available=self.available)
        args.update(kw)
        return self.d.offer(**args)

    def test_first_scene_then_no_replay_or_overlap(self):
        self.assertIsNone(self.offer())
        self.now += 56
        plan = self.offer()
        self.assertIsNotNone(plan)
        self.d.started(plan)
        self.assertIsNone(self.offer(opportunity=True))
        self.now += 46
        self.assertIsNone(self.offer())  # old opportunity expired
        nxt = self.offer(opportunity=True)
        self.assertNotEqual(nxt.name, plan.name)
        self.d.started(nxt)
        self.now += 1000
        self.assertIsNone(self.offer())  # no backlog even after many minutes

    def test_blocked_offer_and_suppression(self):
        self.now += 56
        self.assertIsNone(self.offer(eligible=False, opportunity=True))
        self.d.suppress()
        self.assertIsNone(self.offer())
        self.now += 31
        self.assertIsNotNone(self.offer())
        self.d.started(self.offer())
        self.now += 60
        self.offer(enabled=False, opportunity=True)
        self.assertIsNone(self.offer())
        self.now += 9.
        self.assertIsNotNone(self.offer(opportunity=True))

    def test_completion_has_a_quiet_afterglow(self):
        self.now += 56
        plan=self.offer()
        self.d.started(plan)
        self.now += 40
        self.d.finished()
        self.now += 10
        self.assertIsNone(self.offer(opportunity=True))
        self.now += 11
        self.assertIsNotNone(self.offer())

    def test_explicit_commit_only(self):
        self.now += 57
        first = self.offer(available=("read",))
        self.assertEqual(first.name, "read")
        # Failed to render: no cooldown before an actual successful start.
        second = self.offer(available=("read",))
        self.assertEqual(second.name, "read")
        self.d.started(second)
        self.now += 55
        self.assertIsNone(self.offer(available=("read",), opportunity=True))
        self.now += 250
        self.assertEqual(self.offer(available=("read",), opportunity=True).name, "read")

    def test_v4_never_offers_partial_or_receipt_only_art(self):
        strip=[((10,i),200,0.) for i in range(4)]
        frames={"episode_weather_wind_pinwheel":strip[:3],
                "episode_groom_tail_enter":strip[:1],
                "episode_groom_tail_hold":strip[:1]}
        for name in ("eat_seed","eat_cake","shopwrap"):
            for phase in ("enter","hold","exit"):
                frames["episode_"+name+"_"+phase]=strip
        self.assertFalse(available_episodes(frames,v4=True))
        frames["episode_groom_tail_exit"]=strip[:1]
        frames["episode_weather_wind_pinwheel"]=strip
        self.assertEqual(set(available_episodes(frames,v4=True)),{"groom_tail","weather_wind_pinwheel"})
        seq=compose_episode(EpisodePlan("weather_wind_pinwheel",(3200,)),frames,(0,0))
        self.assertIn((strip[2][0],3200,0.),seq)
        self.assertEqual(seq[-2][0],strip[3][0])

    def test_vignette_compilation_and_transitions(self):
        n = (0, 0)
        frames = {k: [((1, i), 200, 0.) for i in range(4)] for k in SPECS}
        frames["episode_read_enter"] = [((2, 0), 160, 0.), ((2, 1), 180, 0.)]
        frames["episode_read_exit"] = [((3, 0), 160, 0.), ((3, 1), 180, 0.)]
        for name in SPECS:
            plan = EpisodePlan(name, (5000, 5500, 6000))
            seq = compose_episode(plan, frames, n)
            self.assertEqual(seq[0][0], n)
            self.assertEqual(seq[-1][0], n)
            self.assertGreater(sum(d for _,d,_ in seq), 15000)
            self.assertLess(sum(d for _,d,_ in seq), 45000)
            self.assertEqual(sum(d >= 5000 for _,d,_ in seq[:-1]), 3)
            self.assertEqual(seq[-1][1], SPECS[name].settle_ms)
            self.assertTrue(all(offset == 0. for _,_,offset in seq))
            if name == "read":
                self.assertEqual(seq[1][0], (2, 0))
                self.assertEqual(seq[-2][0], (3, 1))
        self.assertFalse(compose_episode(EpisodePlan("read", (5000,)), {}, n))

class GuestAndRest(unittest.TestCase):
    def test_guest_poses_are_phased_not_repeated_waving(self):
        for duration in (8.,11.,14.):
            self.assertEqual(visitor_phase(0.,duration),0)
            self.assertEqual(visitor_phase(1.2,duration),1)
            self.assertEqual(visitor_phase(duration*.38+.2,duration),2)
            self.assertEqual(visitor_phase(duration*.65,duration),1)
            self.assertEqual(visitor_phase(duration-.3,duration),3)

    def test_nap_rhythm_has_local_daypart_and_preference(self):
        morn = nap_profile(8)
        night = nap_profile(2)
        noon = nap_profile(13)
        self.assertGreater(morn.awake_s[0], night.awake_s[0])
        self.assertGreater(night.rest_s[1], morn.rest_s[1])
        self.assertGreater(noon.chance, morn.chance)
        self.assertGreater(nap_profile(8,"nap").chance, morn.chance)
        self.assertLess(nap_profile(8,"nap").awake_s[0],morn.awake_s[0])
        self.assertGreater(nap_profile(8,"read").awake_s[0],morn.awake_s[0])
        r = NapRhythm(clock=lambda:100.,local_hour=lambda:13,rng=random.Random(1))
        self.assertTrue(noon.awake_s[0]<=r.next_awake_check("natural")-100<=noon.awake_s[1])
        self.assertTrue(noon.rest_s[0]<=r.duration("natural")<=noon.rest_s[1])

    def test_sleep_is_a_choice_and_a_decline_waits(self):
        rng=Mock()
        rng.random.return_value=.99
        rng.uniform.return_value=70.
        r=NapRhythm(clock=lambda:100.,local_hour=lambda:23,rng=rng)
        self.assertEqual(r.natural_choice(120.,"nap"),(False,120.))
        rng.random.assert_not_called()
        self.assertEqual(r.natural_choice(95.,"nap"),(False,170.))
        self.assertEqual(r.natural_choice(170.,"nap",now=110.),(False,170.))
        self.assertEqual(rng.random.call_count,1)
        rng.random.return_value=0.
        self.assertEqual(r.natural_choice(170.,"nap",now=175.),(True,175.))
        self.assertEqual(rng.random.call_count,2)

class PortableDataPath(unittest.TestCase):
    def test_v3_reuses_project_v2_save_and_copied_build_is_portable(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from main import persistent_data_root
        with TemporaryDirectory() as folder:
            project = Path(folder) / "project"
            exe_home = project / "dist_v3" / "Sundot"
            exe_home.mkdir(parents=True)
            for name in ("main.py", "build.cmd"):
                (project / name).touch()
            self.assertEqual(persistent_data_root(exe_home, True), project / "data_v2")
            self.assertEqual(persistent_data_root(project, False), project / "data_v2")
            copied = Path(folder) / "Sundot"
            copied.mkdir()
            self.assertEqual(persistent_data_root(copied, True), copied / "data")


if __name__ == "__main__":
    unittest.main()
