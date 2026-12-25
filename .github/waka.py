"""Render the last 168 hours of WakaTime activity, including unclassified time."""

import json
import os
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

BASE = "https://wakatime.com/api/v1/users/current/"
ZONE = ZoneInfo("America/Los_Angeles")
START = "<!--START_SECTION:waka-->"
END = "<!--END_SECTION:waka-->"


def duration(seconds):
    hours, minutes = divmod(int(seconds // 60), 60)
    parts = []
    if hours:
        parts.append(f"{hours} hr" + ("s" if hours != 1 else ""))
    if minutes or not hours:
        parts.append(f"{minutes} min" + ("s" if minutes != 1 else ""))
    return " ".join(parts)


def report(languages):
    total = round(sum(languages.values()), 6)
    lines = [f"Total Time: {duration(total)}"]
    if total:
        lines.append("")
        for name, seconds in languages.most_common(5):
            percent = 100 * seconds / total
            blocks, fraction = divmod(round(percent), 4)
            bar = "█" * blocks + ("", "░", "▒", "▓")[fraction]
            lines.append(f"{name:<14}{duration(seconds):<22}{bar:░<25}   {percent:5.2f} %")
    return "\n".join(lines)


def update(readme, languages):
    before, rest = readme.split(START)
    _, after = rest.split(END)
    return f"{before}{START}\n\n```txt\n{report(languages)}\n```\n\n{END}{after}"


def fetch(token, endpoint, **params):
    url = BASE + endpoint + "?" + urlencode(dict(params, timezone=ZONE.key))
    request = Request(url, headers={"Authorization": "Bearer " + token})
    for attempt in range(3):
        try:
            with urlopen(request, timeout=65) as response:
                return json.load(response)
        except (TimeoutError, URLError) as error:
            if isinstance(error, HTTPError) and error.code < 500 and error.code != 429:
                raise
            if attempt == 2:
                raise
            sleep(10 * (attempt + 1))


def rolling_week(token, now):
    # Subtract elapsed time in UTC before finding WakaTime's local calendar dates.
    end = now.astimezone(timezone.utc)
    start = end - timedelta(hours=168)
    first = start.astimezone(ZONE).date()
    last = end.astimezone(ZONE).date()
    full_days = [first + timedelta(days=i) for i in range(1, (last - first).days)]

    with ThreadPoolExecutor(max_workers=3) as pool:
        middle = pool.submit(fetch, token, "summaries", start=full_days[0], end=full_days[-1])
        edges = [
            pool.submit(fetch, token, "durations", date=day, slice_by="language")
            for day in (first, last)
        ]

    summary = middle.result()
    if [d["range"]["date"] for d in summary["data"]] != [d.isoformat() for d in full_days]:
        raise ValueError("Incomplete WakaTime summaries")

    languages = Counter()
    for day in summary["data"]:
        for row in day["languages"]:
            languages[row["name"]] += row["total_seconds"]
    if abs(sum(languages.values()) - summary["cumulative_total"]["seconds"]) > 1:
        raise ValueError("Language times do not match the WakaTime total")

    for day, future in zip((first, last), edges):
        result = future.result()
        if datetime.fromisoformat(result["start"]).astimezone(ZONE).date() != day:
            raise ValueError("Unexpected WakaTime duration date")
        for row in result["data"]:
            t = row["time"]
            seconds = round(min(t + row["duration"], end.timestamp()) - max(t, start.timestamp()), 6)
            if seconds > 0:
                languages[row["language"] or "Other"] += seconds
    return languages


if __name__ == "__main__":
    languages = rolling_week(os.environ["WAKATIME_OAUTH_TOKEN"], datetime.now(timezone.utc))
    path = Path("README.md")
    path.write_text(update(path.read_text(), languages))
