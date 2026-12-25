"""Render the same seven days and total as the WakaTime dashboard."""

import json
import os
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

URL = "https://wakatime.com/api/v1/users/current/summaries?range=last_7_days"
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


def report(summary):
    days = summary["data"]
    dates = [date.fromisoformat(day["range"]["date"]) for day in days]
    if len(dates) != 7 or dates != [dates[0] + timedelta(days=i) for i in range(7)]:
        raise ValueError("Expected seven consecutive WakaTime summaries")

    total = summary["cumulative_total"]["seconds"]
    languages = Counter()
    for day in days:
        for row in day["languages"]:
            languages[row["name"]] += row["total_seconds"]
    if abs(sum(languages.values()) - total) > 1:
        raise ValueError("Language times do not match the WakaTime total")

    lines = [f"{dates[0]} to {dates[-1]}", f"Total Time: {duration(total)}"]
    if total:
        lines.append("")
        for name, seconds in languages.most_common(5):
            percent = 100 * seconds / total
            blocks, fraction = divmod(round(percent), 4)
            bar = "█" * blocks + ("", "░", "▒", "▓")[fraction]
            lines.append(f"{name:<14}{duration(seconds):<22}{bar:░<25}   {percent:5.2f} %")
    return "\n".join(lines)


def update(readme, summary):
    before, rest = readme.split(START)
    _, after = rest.split(END)
    return f"{before}{START}\n\n```txt\n{report(summary)}\n```\n\n{END}{after}"


def fetch(token):
    request = Request(URL, headers={"Authorization": "Bearer " + token})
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


if __name__ == "__main__":
    summary = fetch(os.environ["WAKATIME_OAUTH_TOKEN"])
    path = Path("README.md")
    path.write_text(update(path.read_text(), summary))
