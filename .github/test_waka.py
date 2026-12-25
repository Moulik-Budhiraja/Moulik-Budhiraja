import io
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from waka import END, START, fetch, report, update


def week():
    return {
        "data": [{"range": {"date": f"2026-12-{day}"}, "languages": []} for day in range(18, 25)],
        "cumulative_total": {"seconds": 0},
    }


class WeeklyReportTest(unittest.TestCase):
    def test_other_today_and_languages_below_top_five_count_toward_total(self):
        summary = week()
        summary["data"][0]["languages"] = [
            {"name": name, "total_seconds": 600} for name in "ABCDEF"
        ]
        summary["data"][-1]["languages"] = [{"name": "Other", "total_seconds": 3600}]
        summary["cumulative_total"]["seconds"] = 7200
        result = report(summary)
        self.assertEqual(result.splitlines()[0], "Total Time: 2 hrs")
        self.assertRegex(result, r"Other +1 hr +.*50\.00 %")
        self.assertEqual(len(result.splitlines()), 7)

    def test_empty_week_and_repeat_update(self):
        result = update(f"intro{START}old{END}footer", week())
        self.assertEqual(report(week()), "Total Time: 0 mins")
        self.assertIn("Total Time: 0 mins", result)
        self.assertTrue(result.startswith("intro"))
        self.assertTrue(result.endswith("footer"))
        self.assertEqual(result, update(result, week()))

    def test_incomplete_week_is_rejected(self):
        summary = week()
        summary["data"].pop()
        with self.assertRaises(ValueError):
            report(summary)

    @patch("waka.sleep")
    @patch("waka.urlopen")
    def test_retry_transient_errors(self, open_url, sleep):
        open_url.side_effect = [
            TimeoutError(),
            HTTPError("url", 502, "Bad Gateway", {}, None),
            io.BytesIO(b'{"data": []}'),
        ]
        self.assertEqual(fetch("test"), {"data": []})
        self.assertEqual(sleep.call_count, 2)

    @patch("waka.urlopen")
    def test_fail_immediately_on_rejected_token(self, open_url):
        open_url.side_effect = HTTPError("url", 403, "Forbidden", {}, None)
        with self.assertRaises(HTTPError):
            fetch("test")
        self.assertEqual(open_url.call_count, 1)
