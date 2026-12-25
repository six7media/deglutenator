"""The standard footer. Its wording is in footer.json, so no page repeats it."""

import json
import subprocess
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

HOME = ZoneInfo("America/Chicago")


@dataclass(frozen=True)
class Footer:
    company: str
    company_url: str
    updated: date
    license: str
    repositories: list[tuple[str, str]]
    contact: str
    privacy: str

    @property
    def day(self) -> str:
        return f"{self.updated:%B} {self.updated.day}, {self.updated.year}"


def read(path: Path) -> Footer:
    data = json.loads(path.read_text("utf-8"))
    return Footer(
        company=data["company"]["name"],
        company_url=data["company"]["url"],
        updated=_updated(path),
        license=data["license"],
        repositories=[(item["name"], item["url"]) for item in data["repositories"] if item["public"]],
        contact=data["contact"],
        privacy="/" + data["privacy"].rstrip("/"),
    )


def _updated(path: Path) -> date:
    """The day the app last changed: the last commit's, or the file's own date where there's no Git.

    Images are built from an archive whose files carry the commit's date.
    """
    try:
        answer = subprocess.run(
            ["git", "log", "-1", "--format=%ct"],  # noqa: S607
            cwd=path.resolve().parent, capture_output=True, text=True, check=True, timeout=5,
        )  # fmt: skip
        seconds = float(answer.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        seconds = path.stat().st_mtime
    return datetime.fromtimestamp(seconds, HOME).date()
