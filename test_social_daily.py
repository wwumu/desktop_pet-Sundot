"""V4.2 social scheduling and positive habits; temporary sidecar only."""
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import random
import unittest
from daily_life import DailyLife, SOCIAL_TOYS
from social_interaction import SocialContext, SocialDirector


class SocialDailyTests(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/"daily-life.json"
        self.at=datetime(2027,1,2,0,1)
        self.mono=1.
        self.daily=self.open()

    def open(self):
        return DailyLife(self.path,wall=lambda:self.at,clock=lambda:self.mono)

    def director(self,**kwargs):
        return SocialDirector(clock=lambda:self.mono,wall=lambda:self.at,
            first_delay=(0,0),available=SOCIAL_TOYS,
            budget=self.daily.social_budget(),rng=random.Random(8),**kwargs)

    def test_budget_only_actual_confirmation_and_cross_restart(self):
        d=self.director(day_limit=1)
        event=d.tick(SocialContext())
        self.assertEqual(self.daily.social_budget()["shown"],0)
        self.assertEqual(d.budget_snapshot()["shown"],0)
        self.assertFalse(self.daily.record_social_budget(d.budget_snapshot()))
        self.assertTrue(d.confirm_shown(event.token,SocialContext(busy="social")))
        self.assertTrue(self.daily.record_social_budget(d.budget_snapshot()))
        self.assertFalse(self.daily.record_social_budget(d.budget_snapshot()))
        self.daily=self.open()
        d=self.director(day_limit=1)
        self.assertEqual(d.budget_snapshot()["shown"],1)
        self.assertIsNone(d.tick(SocialContext()))
        # A natural day boundary applies even before 04:00.
        self.at+=timedelta(days=1)
        self.assertEqual(self.daily.social_budget(),{"day":"2027-01-03","shown":0})
        self.assertIsNotNone(self.director(day_limit=1).tick(SocialContext()))

    def test_budget_rollback_and_invalid(self):
        self.assertTrue(self.daily.record_social_budget({"day":"2027-01-02","shown":4}))
        self.at-=timedelta(days=1)
        self.daily=self.open()
        self.assertEqual(self.daily.social_budget(),{"day":"2027-01-02","shown":4})
        for payload in ({"day":"2027-01-01","shown":1},{"day":"2027-01-02","shown":2},
                        {"day":"2027-01-02","shown":7},{"day":"2028-01-01","shown":2},
                        {"day":"2027-01-02","shown":True},None):
            self.assertFalse(self.daily.record_social_budget(payload))
        self.daily.reset_habits()
        self.assertEqual(self.daily.social_budget()["shown"],4)
        # V4.3 permits six genuinely confirmed invitations and retains the
        # expanded count through reload; old saves with four still migrate.
        self.at+=timedelta(days=1)
        self.assertTrue(self.daily.record_social_budget({"day":"2027-01-02","shown":6}))
        self.daily=self.open()
        self.assertEqual(self.daily.social_budget()["shown"],6)

    def test_independent_days_same_day_dedup_and_decay(self):
        self.assertTrue(self.daily.record_social_play("ball",event_id="real1"))
        self.assertFalse(self.daily.record_social_play("ball",event_id="real2"))
        self.assertEqual(self.daily.social_weights(),dict.fromkeys(SOCIAL_TOYS,1.))
        self.at+=timedelta(days=1)
        self.daily=self.open()
        self.assertFalse(self.daily.record_social_play("ball",event_id="real2"))
        self.assertFalse(self.daily.record_social_play("paper_butterfly",event_id="real1"))
        self.assertTrue(self.daily.record_social_play("ball",event_id="real3"))
        boosted=self.daily.social_weights()["ball"]
        self.assertGreater(boosted,1.)
        self.assertEqual(self.daily.social_weights()["paper_butterfly"],1.)
        self.assertEqual(self.daily.habits()["play"],0.)
        self.assertFalse(self.daily.recent_memories())
        self.at+=timedelta(days=3)
        self.assertLess(self.daily.social_weights()["ball"],boosted)
        self.at+=timedelta(days=14)
        self.assertEqual(self.daily.social_weights()["ball"],1.)

    def test_only_whitelisted_positive_events_bounded_and_resettable(self):
        for invalid in ("timeout","decline","touch","play",None,[]):
            self.assertFalse(self.daily.record_social_play(invalid,event_id="x"))
        self.assertFalse(self.daily.record_social_play("ball",event_id=None))
        for i in range(24):
            self.at+=timedelta(days=1)
            self.assertTrue(self.daily.record_social_play("ball",event_id=f"ball-{i}"))
            self.assertTrue(self.daily.record_social_play("paper_butterfly",event_id=f"butterfly-{i}"))
        self.daily=self.open()
        data=json.loads(self.path.read_text())
        self.assertEqual(set(data["social_preferences"]),set(SOCIAL_TOYS))
        for rows in data["social_preferences"].values():
            self.assertLessEqual(len(rows),7)
        for weight in self.daily.social_weights().values():
            self.assertLessEqual(weight,1.6)
        self.assertNotIn("ball-23",self.path.read_text())
        self.daily.reset_habits()
        self.assertEqual(self.open().social_weights(),dict.fromkeys(SOCIAL_TOYS,1.))

    def test_old_and_malformed_optional_fields(self):
        data=json.loads(self.path.read_text())
        data.pop("social_budget")
        data.pop("social_preferences")
        self.path.write_text(json.dumps(data))
        d=self.open()
        self.assertEqual(d.social_budget()["shown"],0)
        self.assertEqual(d.social_weights(),dict.fromkeys(SOCIAL_TOYS,1.))
        data["social_budget"]={"day":"broken","shown":999}
        data["social_preferences"]={"ball":[{},True,"broken","2027-01-02","2027-01-02"],
                                    "paper_butterfly":"bad","unknown":["2027-01-01"]}
        self.path.write_text(json.dumps(data))
        d=self.open()
        self.assertEqual(d.social_budget()["shown"],0)
        self.assertEqual(d.social_weights(),dict.fromkeys(SOCIAL_TOYS,1.))

    def test_weighted_invites_stay_random_and_asset_gated(self):
        d=self.director()
        choices=[d._choose_toy(SOCIAL_TOYS,{"ball":1000,"paper_butterfly":-50})
                 for _ in range(500)]
        self.assertGreater(choices.count("ball"),250)
        self.assertGreater(choices.count("paper_butterfly"),120)
        self.assertEqual(d.tick(SocialContext(),available=("paper_butterfly",),
                                weights={"ball":1.6}).toy,"paper_butterfly")


if __name__=="__main__":
    unittest.main()
