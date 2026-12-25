import io
import unittest
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch
from urllib.error import HTTPError

from waka import END, START, ZONE, fetch, report, rolling_week, update


def response(token, endpoint, **params):
    if endpoint == "durations":
        start = datetime.combine(params["date"], datetime.min.time(), ZONE)
        return {"start": start.astimezone(timezone.utc).isoformat(), "data": []}

    days = []
    day = params["start"]
    while day <= params["end"]:
        days.append({"range": {"date": day.isoformat()}, "languages": []})
        day += timedelta(days=1)
    return {"data": days, "cumulative_total": {"seconds": 0}}


class WeeklyReportTest(unittest.TestCase):
    def test_clip_both_ends_and_count_full_days_once(self):
        now = datetime(2026, 12, 25, 9, 10, tzinfo=timezone.utc)

        def periods(token, endpoint, **params):
            data = response(token, endpoint, **params)
            if endpoint == "summaries":
                self.assertEqual(params, {"start": date(2026, 12, 19), "end": date(2026, 12, 24)})
                data["data"][0]["languages"] = [{"name": "Swift", "total_seconds": 3600}]
                data["cumulative_total"]["seconds"] = 3600
            else:
                self.assertEqual(params["slice_by"], "language")
                first = params["date"] == date(2026, 12, 18)
                edge = now.timestamp() - (604800 if first else 0)
                data["data"] = [
                    {"time": edge - 90, "duration": 120, "language": None if first else "Swift"},
                    {"time": edge - 180 if first else edge, "duration": 60, "language": "Excluded"},
                ]
            return data

        with patch("waka.fetch", side_effect=periods):
            counts = rolling_week("test", now)
        self.assertEqual(dict(counts), {"Swift": 3690, "Other": 30})
        self.assertEqual(report(counts).splitlines()[0], "Total Time: 1 hr 2 mins")

    def test_exactly_168_hours_across_clock_changes_and_year_boundary(self):
        def continuous(token, endpoint, **params):
            data = response(token, endpoint, **params)
            if endpoint == "durations":
                start = datetime.fromisoformat(data["start"]).astimezone(ZONE)
                end = start + timedelta(days=1)
                data["data"] = [{"time": start.timestamp(), "duration": end.timestamp() - start.timestamp(),
                                 "language": "Swift"}]
            else:
                for day in data["data"]:
                    start = datetime.fromisoformat(day["range"]["date"]).replace(tzinfo=ZONE)
                    seconds = (start + timedelta(days=1)).timestamp() - start.timestamp()
                    day["languages"] = [{"name": "Swift", "total_seconds": seconds}]
                    data["cumulative_total"]["seconds"] += seconds
            return data

        for instant in ("2026-03-10T00:30", "2026-11-03T23:30", "2027-01-01T00:00"):
            now = datetime.fromisoformat(instant).replace(tzinfo=ZONE)
            with self.subTest(instant=instant), patch("waka.fetch", side_effect=continuous):
                self.assertEqual(rolling_week("test", now), {"Swift": 168 * 3600})

    def test_other_and_languages_below_top_five_count_toward_total(self):
        counts = Counter({name: 600 for name in "ABCDEF"})
        counts["Other"] = 3600
        result = report(counts)
        self.assertEqual(result.splitlines()[0], "Total Time: 2 hrs")
        self.assertRegex(result, r"Other +1 hr +.*50\.00 %")
        self.assertEqual(len(result.splitlines()), 7)

    def test_empty_week_and_repeat_update(self):
        result = update(f"intro{START}old{END}footer", Counter())
        self.assertEqual(report(Counter()), "Total Time: 0 mins")
        self.assertIn("Total Time: 0 mins", result)
        self.assertTrue(result.startswith("intro"))
        self.assertTrue(result.endswith("footer"))
        self.assertEqual(result, update(result, Counter()))

    def test_incomplete_week_is_rejected(self):
        def incomplete(token, endpoint, **params):
            data = response(token, endpoint, **params)
            if endpoint == "summaries":
                data["data"].pop()
            return data

        with patch("waka.fetch", side_effect=incomplete), self.assertRaises(ValueError):
            rolling_week("test", datetime.now(timezone.utc))

    @patch("waka.sleep")
    @patch("waka.urlopen")
    def test_retry_transient_errors(self, open_url, sleep):
        open_url.side_effect = [
            TimeoutError(),
            HTTPError("url", 502, "Bad Gateway", {}, None),
            io.BytesIO(b'{"data": []}'),
        ]
        self.assertEqual(fetch("test", "summaries"), {"data": []})
        self.assertEqual(sleep.call_count, 2)

    @patch("waka.urlopen")
    def test_fail_immediately_on_rejected_token(self, open_url):
        open_url.side_effect = HTTPError("url", 403, "Forbidden", {}, None)
        with self.assertRaises(HTTPError):
            fetch("test", "summaries")
        self.assertEqual(open_url.call_count, 1)
