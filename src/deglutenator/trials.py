"""The recipe tests: every recipe in knowledge/test-recipes.yml, gluten-free and then vegan as well.

A run belongs to the server, not to the page, so closing the browser doesn't end it. Its report is saved after
every test, so a run that was stopped can carry on from there.
"""

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import yaml

from .chatgpt import ChatGPTError, LimitReached, NeedsSignIn
from .schemas import Result
from .wishes import Wishes

Convert = Callable[[str, Wishes], Awaitable[Result]]
LONGEST = 600  # Seconds before a test is given up on, so one lost answer can't hold up the rest.
SLOW = 180  # Seconds before the page says that a test is taking longer than usual.
IN_A_ROW = 3  # Tests in a row without an answer from ChatGPT before the run stops.
USUAL = 45  # Seconds for one test, until a run has shown the real figure.
ENOUGH = 3  # Tests timed before an estimate stops being called a guess.
CUT_OFF = "The app restarted, for example for an update."
log = logging.getLogger(__name__)


def spell(seconds: float) -> str:
    """A length of time in words: "40 seconds", "12 minutes", "1 hour 5 minutes"."""
    if seconds < 60:
        return _many(int(seconds), "second")
    minutes = round(seconds / 60)
    if minutes < 60:
        return _many(minutes, "minute")
    hours, rest = divmod(minutes, 60)
    return _many(hours, "hour") + (f" {_many(rest, 'minute')}" if rest else "")


def _many(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


class Trials:
    def __init__(self, file: Path, recipes: Path, convert: Convert) -> None:
        self.file, self.recipes, self.convert = file, recipes, convert
        self._task: asyncio.Task[None] | None = None
        self._report: dict[str, Any] = self._read()
        self._now: dict[str, Any] = {}

    @property
    def running(self) -> bool:
        return bool(self._task and not self._task.done())

    def start(self, carry_on: bool = False) -> None:
        """Start a run, or carry on with the tests that the last one didn't reach."""
        if self.running:
            return
        old = self._report
        if not (carry_on and old.get("results")):
            last = None
            if old.get("results"):
                day = old.get("finished") or old["started"]
                last = {"passed": self._passed(), "done": len(old["results"]), "when": day}
            self._report = {"started": time.time(), "spent": 0.0, "results": [], "previous": last}
        self._report |= {"state": "running", "why": "", "total": len(self._jobs())}
        self._write()
        self._task = asyncio.create_task(self._run())

    def stop(self, why: str) -> None:
        if self._task and self.running:
            self._task.cancel()
            self._end("stopped", why)

    def view(self) -> dict[str, Any]:
        """Everything the page shows."""
        total = len(self._jobs())
        report, results = self._report, self._report.get("results", [])
        done, failed = len(results), [entry for entry in results if not entry["ok"]]
        timed = [entry["seconds"] for entry in results if "seconds" in entry]
        each = sum(timed) / len(timed) if timed else USUAL
        state = report.get("state", "never")
        view = {
            "state": state,
            "why": report.get("why", ""),
            "started": report.get("started"),
            "finished": report.get("finished"),
            "previous": report.get("previous"),
            "took": spell(report.get("spent", 0)) if report.get("spent") else "",
            "recipes": total // 2,
            "total": report.get("total", total) if state != "never" else total,
            "done": done,
            "passed": done - len(failed),
            "failed": failed,
            "good": [entry for entry in results if entry["ok"]],
            "whole_run": spell(total * each),
            "guess": len(timed) < ENOUGH,
            "enough": ENOUGH,
        }
        view["left"] = max(view["total"] - done, 0)
        if self.running and self._now:
            busy = time.time() - self._now["since"]
            view["now"] = self._now
            view["busy_for"], view["slow"] = spell(busy), busy > SLOW
            view["time_left"] = spell((view["left"] - 1) * each + max(each - busy, 10))
        return view

    # The run

    def _jobs(self) -> list[tuple[dict[str, Any], bool]]:
        recipes = yaml.safe_load(self.recipes.read_text("utf-8"))["recipes"]
        return [(recipe, vegan) for recipe in recipes for vegan in (False, True)]

    async def _run(self) -> None:
        finished = {(entry["name"], entry["vegan"]) for entry in self._report["results"]}
        for recipe, vegan in self._jobs():
            if (recipe["name"], vegan) in finished:
                continue
            self._now = {"name": recipe["name"], "vegan": vegan, "since": time.time()}
            try:
                entry = await self._try(recipe, vegan)
            except (LimitReached, NeedsSignIn) as error:
                # Every test after this one would fail the same way, so nothing is recorded for it.
                self._end("stopped", str(error))
                return
            seconds = round(time.time() - self._now["since"], 1)
            self._report["results"].append({"name": recipe["name"], "vegan": vegan, "seconds": seconds, **entry})
            self._report["spent"] = self._report.get("spent", 0) + seconds
            last = self._report["results"][-IN_A_ROW:]
            if len(last) == IN_A_ROW and all(entry.get("unanswered") for entry in last):
                del self._report["results"][-IN_A_ROW:]
                self._end("stopped", f"ChatGPT didn't answer {IN_A_ROW} tests in a row. {last[-1]['why']}")
                return
            self._write()
        self._end("finished")

    async def _try(self, recipe: dict[str, Any], vegan: bool) -> dict[str, Any]:
        wishes = Wishes(vegan=vegan, **{k: v for k, v in recipe.items() if k in Wishes.model_fields})
        expected = recipe.get("vegan_expect" if vegan else "expect", "converted")
        try:
            async with asyncio.timeout(LONGEST):
                result = await self.convert(recipe["text"], wishes)
        except (LimitReached, NeedsSignIn):
            raise
        except ChatGPTError as error:
            return {"ok": False, "why": str(error), "unanswered": True}
        except TimeoutError:
            return {"ok": False, "why": f"It took more than {spell(LONGEST)}, so I moved on."}
        except Exception as error:
            log.exception("A recipe test broke")
            return {"ok": False, "why": f"The app itself broke on this one ({type(error).__name__})."}
        ok = ("converted" if result.ok else "declined") == expected
        why = "" if ok else result.message or "The app converted it, but it should have turned it down."
        problems = [] if ok else result.problems
        return {"ok": ok, "expected": expected, "why": why, "problems": problems, "got": result.model_dump()}

    # The report

    def _passed(self) -> int:
        return sum(entry["ok"] for entry in self._report["results"])

    def _end(self, state: str, why: str = "") -> None:
        self._now = {}
        self._report |= {"state": state, "why": why, "finished": time.time()}
        self._write()

    def _write(self) -> None:
        new = self.file.with_suffix(".new")
        new.write_text(json.dumps(self._report, ensure_ascii=False, indent=1), "utf-8")
        new.replace(self.file)

    def _read(self) -> dict[str, Any]:
        """The last report. One that still says it's running was cut off by a restart."""
        try:
            report: dict[str, Any] = json.loads(self.file.read_text("utf-8"))
        except (FileNotFoundError, ValueError):
            return {}
        for entry in report["results"]:  # Reports from before 2026-12-25 kept the reason inside the result.
            entry.setdefault("why", entry.get("got", {}).get("message", ""))
        whole = len(report["results"]) >= report["total"]
        if report.get("state", "running") == "running":
            report |= {"state": "finished", "why": ""} if whole else {"state": "stopped", "why": CUT_OFF}
        return report
