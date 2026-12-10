"""Build a daily recap from explicit Instagram observations and local publish receipts.

Run python -m tools.retention_recap INPUT.json. The input has reels (observed
fields keyed by media_id), optional publications (local metadata keyed by the
same Instagram ID), and optional account (an independent account observation).
Breakdown buckets have percent (0–100) and/or count as returned by the source.
"""
import argparse
from datetime import datetime
import json
import math
from pathlib import Path
from statistics import median

BREAKDOWNS = ("age", "gender", "country", "follower_status", "view_source")
METRICS = ("views", "average_watch_seconds", "reels_skip_rate_percent", "retention_graph_available",
           "retention_drop_points")
PUBLISH_FIELDS = ("published_at", "duration_seconds", "first_line")
NEWS_LANES = {"daily_news", "hot", "tech_files"}
MIN_CONFIDENCE_VIEWS = 50


def _number(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def _timestamp(value):
    result = datetime.fromisoformat(value)
    if result.utcoffset() is None:
        raise ValueError("Timestamps must identify their time zone")
    return result


def reel_record(observed, publication):
    record = {"media_id": str(observed["media_id"])}
    for key in (*PUBLISH_FIELDS, "lane"):
        value = observed.get(key)
        if value is None:
            value = publication.get(key)
        if value is not None:
            record[key] = value
    for key in (*METRICS, "captured_at"):
        if observed.get(key) is not None:
            record[key] = observed[key]
    if "retention_drop_points" in record:
        record["drop_point_basis"] = "GRAPH" if record.get("retention_graph_available") is True else "INFERENCE"
    if "published_at" in record and "captured_at" in record:
        elapsed = _timestamp(record["captured_at"]) - _timestamp(record["published_at"])
        if elapsed.total_seconds() >= 0:
            record["days_live"] = round(elapsed.total_seconds() / 86400, 2)
    views = record.get("views")
    if _number(views):
        record["low_confidence_percentages"] = views < MIN_CONFIDENCE_VIEWS
    record["audience"] = {}
    for field in BREAKDOWNS:
        data = observed.get("audience", {}).get(field)
        if data:
            buckets = {}
            for label, bucket in data.items():
                supplied = {k: bucket[k] for k in ("percent", "count") if _number(bucket.get(k))
                            and (k != "percent" or bucket[k] <= 100)}
                if supplied:
                    buckets[label] = supplied
            if buckets:
                record["audience"][field] = buckets
    record["missing_audience_coverage"] = [key for key in BREAKDOWNS if key not in record["audience"]]
    record["missing_metrics"] = [key for key in (*METRICS, *PUBLISH_FIELDS) if key not in record]
    return record


def aggregate_breakdown(reels, field):
    observed = [reel for reel in reels if field in reel["audience"]]
    eligible = [reel for reel in observed if _number(reel.get("views")) and any(
        "percent" in bucket for bucket in reel["audience"][field].values())]
    coverage = sum(reel["views"] for reel in eligible)
    labels = sorted({label for reel in observed for label in reel["audience"][field]})
    buckets = {}
    for label in labels:
        rows = [(reel, reel["audience"][field].get(label, {})) for reel in eligible]
        weighted = [(reel["views"], bucket["percent"]) for reel, bucket in rows if "percent" in bucket]
        bucket_views = sum(views for views, _ in weighted)
        reported_counts = [reel["audience"][field][label]["count"] for reel in observed
                           if "count" in reel["audience"][field].get(label, {})]
        result = {"reels_with_percent": len(weighted), "views_with_percent": bucket_views}
        if bucket_views:
            result["weighted_percent"] = round(sum(views * percent for views, percent in weighted) / bucket_views, 2)
            result["low_confidence"] = bucket_views < MIN_CONFIDENCE_VIEWS
        if reported_counts:
            result.update(count=sum(reported_counts), reels_with_count=len(reported_counts))
        buckets[label] = result
    return {"reels_returning_breakdown": len(observed), "weighted_reels": len(eligible), "covered_views": coverage,
            "missing_coverage": [reel["media_id"] for reel in reels if reel not in observed],
            "unweighted_coverage": [reel["media_id"] for reel in observed if reel not in eligible],
            "buckets": buckets}


def build_recap(payload):
    publications = {str(row["media_id"]): row for row in payload.get("publications", [])}
    reels = [reel_record(row, publications.get(str(row["media_id"]), {})) for row in payload["reels"]]
    if len({reel["media_id"] for reel in reels}) != len(reels):
        raise ValueError("Supply one observation per reel for a comparable recap window")
    recap = {"version": 1, "reels": reels, "sample_reels": len(reels),
             "total_reported_views": sum(reel["views"] for reel in reels if _number(reel.get("views"))),
             "reels_missing_views": [reel["media_id"] for reel in reels if not _number(reel.get("views"))],
             "days_live_note": "Compare views only at matched days live; missing capture age is unverified.",
             "audience_rollups": {field: aggregate_breakdown(reels, field) for field in BREAKDOWNS}}
    news_watch = [reel["average_watch_seconds"] for reel in reels
                  if reel.get("lane") in NEWS_LANES and _number(reel.get("average_watch_seconds"))]
    if news_watch:
        measured = median(news_watch)
        recap["news_watch_time"] = {"median_seconds": measured, "sample_reels": len(news_watch),
                                    "exceeds_eight_seconds": measured > 8}
    if "account" in payload:
        recap["account_level"] = payload["account"]
    return recap


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    args = parser.parse_args()
    print(json.dumps(build_recap(json.loads(args.input.read_text())), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
