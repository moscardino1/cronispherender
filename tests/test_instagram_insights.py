import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from tools import instagram_insights as mod

NOW = datetime(2026, 9, 15, 12, tzinfo=timezone.utc)


class FakeClient:
    def __init__(self): self.media_calls=[]
    def media(self, media_id):
        self.media_calls.append(media_id)
        return {"id": media_id, "media_type": "CAROUSEL_ALBUM", "permalink": "https://example.test/p", "like_count": 7, "comments_count": 3}
    def insights(self, media_id):
        return {"reach": 200, "saved": 4, "shares": 6, "follows": 2}, ["views", "profile_activity"]
    def account(self): return {"username": "cronisphere", "followers_count": 100, "media_count": 12}


class InsightsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.old = (mod.HISTORY_PATH, mod.STORE_PATH, mod.ANALYTICS_DIR)
        mod.HISTORY_PATH = self.root / "data/post_history.json"
        mod.STORE_PATH = self.root / "data/instagram_insights.json"
        mod.ANALYTICS_DIR = self.root / "output/analytics"
        mod.HISTORY_PATH.parent.mkdir(parents=True)
        os.environ.pop("GITHUB_CONTENT_LOG_TOKEN", None)
    def tearDown(self):
        mod.HISTORY_PATH, mod.STORE_PATH, mod.ANALYTICS_DIR = self.old
        self.temp.cleanup()
    def history(self, published):
        mod.HISTORY_PATH.write_text(json.dumps({"posts":[{"id":"run","slot":"ai_lunch","topic":"AI","publish":{"instagram_media_id":"123","published_at":published}}]}))
    def run_collect(self, client=None):
        return mod.collect(now=NOW, client=client or FakeClient())

    def test_collects_both_due_windows(self):
        self.history("2026-09-01T00:00:00+00:00")
        result=self.run_collect()
        self.assertEqual(result["collected"],2)
        self.assertEqual({r["window"] for r in json.loads(mod.STORE_PATH.read_text())["media_snapshots"]},{"24h","7d"})
    def test_collects_only_24h_when_7d_future(self):
        self.history("2026-09-13T00:00:00+00:00")
        result=self.run_collect()
        self.assertEqual((result["collected"], result["skipped_future"]),(1,1))
    def test_future_post_skipped(self):
        self.history("2026-09-15T11:00:00+00:00")
        result=self.run_collect()
        self.assertEqual(result["collected"],0)
    def test_rerun_is_idempotent(self):
        self.history("2026-09-01T00:00:00+00:00")
        self.run_collect(); result=self.run_collect()
        self.assertEqual(result["collected"],0)
        self.assertEqual(result["snapshots"],2)
    def test_basic_metrics_and_unavailable_metrics_saved(self):
        self.history("2026-09-13T00:00:00+00:00")
        self.run_collect()
        row=json.loads(mod.STORE_PATH.read_text())["media_snapshots"][0]
        self.assertEqual((row["likes"],row["comments"],row["reach"]),(7,3,200))
        self.assertIn("views",row["unavailable_metrics"])
    def test_account_snapshot_is_daily_and_replaced(self):
        self.history("2026-09-15T11:00:00+00:00")
        self.run_collect(); self.run_collect()
        self.assertEqual(len(json.loads(mod.STORE_PATH.read_text())["account_snapshots"]),1)
    def test_scorecard_math(self):
        rows=mod.scorecard_rows({"media_snapshots":[{"media_id":"1","reach":200,"likes":7,"comments":3,"saved":4,"shares":6,"follows":2}]})
        self.assertEqual(rows[0]["interaction_rate"],.1)
        self.assertEqual(rows[0]["follow_rate"],.01)
    def test_total_interactions_provider_value_wins(self):
        rows=mod.scorecard_rows({"media_snapshots":[{"media_id":"1","reach":100,"total_interactions":40,"likes":1}]})
        self.assertEqual(rows[0]["interaction_rate"],.4)
    def test_scorecard_files_created(self):
        paths=mod.write_scorecards({"media_snapshots":[]})
        self.assertTrue(Path(paths["json"]).exists() and Path(paths["csv"]).exists())
    def test_unavailable_metrics_are_not_counted_as_zero(self):
        row=mod.scorecard_rows({"media_snapshots":[{"reach":100,"likes":0,"comments":0}]})[0]
        self.assertIsNone(row["interaction_rate"])
        self.assertIsNone(row["follow_rate"])
        self.assertIsNone(row["save_share_rate"])
    def test_explainer_format_and_actual_age_survive_measurement(self):
        self.history("2026-09-13T00:00:00+00:00")
        history=json.loads(mod.HISTORY_PATH.read_text())
        history["posts"][0]["editorial_format"]="reader_explainer"
        mod.HISTORY_PATH.write_text(json.dumps(history))
        self.run_collect()
        store=json.loads(mod.STORE_PATH.read_text())
        row=mod.scorecard_rows(store)[0]
        self.assertEqual(row["editorial_format"],"reader_explainer")
        self.assertEqual(row["actual_age_hours"],60)
        self.assertEqual(row["save_share_rate"],.05)
    def test_observed_zero_metrics_remain_zero(self):
        row=mod.scorecard_rows({"media_snapshots":[{"reach":100,"likes":0,"comments":0,"saved":0,"shares":0,"follows":0}]})[0]
        self.assertEqual(row["interaction_rate"],0)
        self.assertEqual(row["follow_rate"],0)
        self.assertEqual(row["save_share_rate"],0)
    def test_remote_first_falls_back_to_local(self):
        self.history("2026-09-01T00:00:00+00:00")
        with patch.object(mod,"_github_read",side_effect=RuntimeError("offline")):
            self.assertEqual(len(mod._load_remote_first(mod.HISTORY_PATH)["posts"]),1)


if __name__ == "__main__": unittest.main()
