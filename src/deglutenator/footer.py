"""The words at the bottom of every page. They come from footer.json, so a self-hoster can use their own."""

import datetime as dt
import json
from pathlib import Path
from typing import Any


def load(path: Path) -> dict[str, Any] | None:
    """The footer's words and the day the site was last updated, or None when there is no footer to show."""
    if not path.exists():
        return None
    footer: dict[str, Any] = json.loads(path.read_text("utf-8"))
    if footer.get("mode") == "none":
        return None
    stamp = path.with_name("updated.txt")  # the container build writes this
    day = dt.date.fromisoformat(stamp.read_text().strip()) if stamp.exists() else dt.date.today()
    return {**footer, "year": day.year, "updated": f"{day:%B} {day.day}, {day.year}"}
