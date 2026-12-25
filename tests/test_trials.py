"""The recipe tests page: progress, stopping, carrying on, and clear reasons."""

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from deglutenator import trials
from deglutenator.chatgpt import ChatGPTError, LimitReached
from deglutenator.schemas import Result
from deglutenator.trials import CUT_OFF, Trials, spell
from deglutenator.wishes import Wishes

RECIPES = """recipes:
  - {name: Muffins, text: muffins}
  - {name: Croissants, text: croissants, expect: declined, vegan_expect: declined}
"""


class Kitchen:
    """Converts everything except croissants, and can break or wait at a given test."""

    def __init__(self) -> None:
        self.seen: list[tuple[str, bool]] = []
        self.trouble: dict[int, Exception] = {}
        self.wait_at = 0

    async def __call__(self, text: str, wishes: Wishes) -> Result:
        self.seen.append((text, wishes.vegan))
        if error := self.trouble.get(len(self.seen)):
            raise error
        if self.wait_at == len(self.seen):
            await asyncio.Event().wait()
        return Result(ok=text != "croissants", vegan=wishes.vegan, message="No rules for this yet.")


@pytest.fixture
def kitchen() -> Kitchen:
    return Kitchen()


def make(folder: Path, kitchen: Kitchen) -> Trials:
    (folder / "recipes.yml").write_text(RECIPES)
    return Trials(folder / "last-test.json", folder / "recipes.yml", kitchen)


async def settle(run: Trials) -> dict[str, Any]:
    for _ in range(50):
        await asyncio.sleep(0)
    return run.view()


def test_a_whole_run_is_counted_and_kept(tmp_path: Path, kitchen: Kitchen) -> None:
    async def go() -> None:
        run = make(tmp_path, kitchen)
        assert run.view()["state"] == "never" and run.view()["total"] == 4
        run.start()
        seen = await settle(run)
        assert (seen["state"], seen["done"], seen["passed"], seen["left"]) == ("finished", 4, 4, 0)
        assert not seen["guess"]
        run.start()
        seen, last = run.view(), run.view()["previous"]
        assert seen["done"] == 0 and seen["guess"] and (last["passed"], last["done"]) == (4, 4)
        assert last["when"] >= seen["started"] - 60
        await settle(run)

    asyncio.run(go())
    assert make(tmp_path, kitchen).view()["state"] == "finished"


def test_a_running_test_is_named_and_can_be_stopped_and_carried_on(tmp_path: Path, kitchen: Kitchen) -> None:
    async def go() -> None:
        run = make(tmp_path, kitchen)
        kitchen.wait_at = 2
        run.start()
        seen = await settle(run)
        assert seen["state"] == "running" and seen["done"] == 1 and seen["time_left"]
        assert (seen["now"]["name"], seen["now"]["vegan"], seen["slow"]) == ("Muffins", True, False)
        run.stop("You stopped it.")
        seen = await settle(run)
        assert (seen["state"], seen["why"], seen["done"], seen["left"]) == ("stopped", "You stopped it.", 1, 3)
        run.start(carry_on=True)
        assert (await settle(run))["passed"] == 4
        assert kitchen.seen.count(("muffins", False)) == 1

    asyncio.run(go())


def test_a_restart_is_explained_and_nothing_is_lost(tmp_path: Path, kitchen: Kitchen) -> None:
    async def go() -> None:
        run = make(tmp_path, kitchen)
        kitchen.wait_at = 3
        run.start()
        await settle(run)
        after = make(tmp_path, kitchen).view()
        assert (after["state"], after["why"], after["done"]) == ("stopped", CUT_OFF, 2)
        run.stop("")

    asyncio.run(go())


def test_a_used_up_plan_stops_the_run_without_failing_the_rest(tmp_path: Path, kitchen: Kitchen) -> None:
    async def go() -> None:
        run = make(tmp_path, kitchen)
        kitchen.trouble = {2: LimitReached("Used up.")}
        run.start()
        seen = await settle(run)
        assert (seen["state"], seen["why"], seen["done"], seen["failed"]) == ("stopped", "Used up.", 1, [])

    asyncio.run(go())


def test_one_bad_answer_fails_one_test_and_three_stop_the_run(tmp_path: Path, kitchen: Kitchen) -> None:
    async def go() -> None:
        run = make(tmp_path, kitchen)
        kitchen.trouble = {1: ChatGPTError("Cut short."), 2: KeyError("x")}
        run.start()
        seen = await settle(run)
        assert seen["state"] == "finished" and seen["passed"] == 2
        assert [entry["why"] for entry in seen["failed"]] == [
            "Cut short.",
            "The app itself broke on this one (KeyError).",
        ]
        kitchen.seen.clear()
        kitchen.trouble = {n: ChatGPTError("No answer.") for n in (2, 3, 4)}
        run.start()
        seen = await settle(run)
        assert seen["state"] == "stopped" and "3 tests in a row" in seen["why"] and seen["done"] == 1

    asyncio.run(go())


def test_a_stuck_test_is_given_up_on(tmp_path: Path, kitchen: Kitchen, monkeypatch: pytest.MonkeyPatch) -> None:
    async def go() -> None:
        monkeypatch.setattr(trials, "LONGEST", 0.01)
        run = make(tmp_path, kitchen)
        kitchen.wait_at = 1
        run.start()
        await asyncio.sleep(0.05)
        seen = await settle(run)
        assert seen["state"] == "finished" and "I moved on" in seen["failed"][0]["why"]

    asyncio.run(go())


def test_an_older_report_still_opens(tmp_path: Path, kitchen: Kitchen) -> None:
    results = [
        {"name": "Muffins", "vegan": False, "ok": True, "got": {"message": ""}},
        {"name": "Muffins", "vegan": True, "ok": False, "got": {"message": "No."}},
    ]
    file = tmp_path / "last-test.json"
    file.write_text(json.dumps({"total": 2, "started": 1.0, "results": results}))
    seen = make(tmp_path, kitchen).view()
    assert seen["state"] == "finished" and seen["failed"][0]["why"] == "No."
    file.write_text(json.dumps({"total": 4, "started": 1.0, "results": results}))
    assert make(tmp_path, kitchen).view()["state"] == "stopped"


@pytest.mark.parametrize(
    ("seconds", "words"),
    [(1, "1 second"), (40, "40 seconds"), (61, "1 minute"), (2400, "40 minutes"), (3900, "1 hour 5 minutes")],
)
def test_times_read_naturally(seconds: float, words: str) -> None:
    assert spell(seconds) == words
