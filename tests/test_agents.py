"""The tools for other people's AI, called over HTTP the way ChatGPT and Claude call them."""

import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from deglutenator import plain
from deglutenator.agents import EACH, MAX_BODY, MAX_LINE, SKILLS
from deglutenator.app import Settings, create_app
from deglutenator.schemas import Result
from deglutenator.visitors import WINDOW, Limit
from deglutenator.wishes import Wishes

from .conftest import GOOD, ROOT, analysis, item, recipe, step

ACCEPT = {"accept": "application/json, text/event-stream"}


@pytest.fixture
def site(tmp_path: Path) -> Iterator[TestClient]:
    """A site nobody has set up, so there is no password, sign-in or AI behind it."""
    with TestClient(create_app(Settings(data=tmp_path, knowledge=ROOT / "knowledge")), headers=ACCEPT) as client:
        yield client


def ask_2026(site: TestClient, method: str, name: str = "", **params: Any) -> Any:
    """One request in the protocol version that carries skills."""
    who = {"protocolVersion": "2026-07-28", "clientInfo": {"name": "t", "version": "1"}, "clientCapabilities": {}}
    meta = {f"io.modelcontextprotocol/{key}": value for key, value in who.items()}
    headers = {"mcp-protocol-version": "2026-07-28", "mcp-method": method, **({"mcp-name": name} if name else {})}
    return post(site, method, headers, _meta=meta, **params).json()["result"]


def post(site: TestClient, method: str, headers: dict[str, str] | None = None, **params: Any) -> Any:
    return site.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, headers=headers)


def use(site: TestClient, tool: str, study: dict[str, Any] | None = None, **more: Any) -> tuple[str, bool]:
    """What the tool says, and whether it's an error."""
    arguments = {"analysis": {**analysis().model_dump(), **(study or {})}, **more}
    result = post(site, "tools/call", name=tool, arguments=arguments).json()["result"]
    return result["content"][0]["text"], result.get("isError", False)


def check(site: TestClient, study: dict[str, Any] | None = None, wishes: Any = None, **changes: Any) -> str:
    return use(site, "check_recipe", study, recipe=recipe(**changes).model_dump(), wishes=wishes or {})[0]


def test_an_assistant_finds_two_harmless_tools_and_how_to_use_them(site: TestClient) -> None:
    hello: dict[str, Any] = {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "t", "version": "1"},
    }
    started = post(site, "initialize", **hello).json()["result"]
    assert "call get_rules" in started["instructions"]
    tools = {tool["name"]: tool for tool in post(site, "tools/list").json()["result"]["tools"]}
    assert set(tools) == {"get_rules", "check_recipe"}
    assert all(tool["title"] and tool["annotations"]["readOnlyHint"] for tool in tools.values())
    assert "muffin-12" in tools["get_rules"]["description"]


def test_a_recipe_goes_from_the_rules_to_a_checked_version(site: TestClient, tmp_path: Path) -> None:
    told, _ = use(site, "get_rules", wishes={"pan": "pizza-12"})
    assert "blend-one-to-one" in told and "a 12-cup muffin tin" in told and "amount first" in told
    shown = check(site)
    assert shown.startswith("PASSED as gluten-free. ") and "1. Whisk 2 cups flour blend" in shown
    assert "King Arthur Baking](https://" in shown and "Always read labels" in shown
    assert not list(tmp_path.iterdir())
    assert "two recipe tools" in site.get("/privacy/").text


def test_an_assistant_with_notes_about_its_cook_finds_the_skill(site: TestClient) -> None:
    found = ask_2026(site, "server/discover")
    assert "io.modelcontextprotocol/skills" in found["capabilities"]["extensions"]
    assert "Never send the notes" in found["instructions"]
    [skill] = ask_2026(site, "skills/list")["skills"]
    assert skill["frontmatter"]["name"] == "convert-recipe"
    [page] = ask_2026(site, "resources/read", name=skill["uri"], uri=skill["uri"])["contents"]
    assert page["text"] == (SKILLS / "convert-recipe" / "SKILL.md").read_text()


def test_the_skill_names_things_that_exist(site: TestClient) -> None:
    """The skill, the verdict and the recipe are written in three places, so keep their words the same."""
    skill = (SKILLS / "convert-recipe" / "SKILL.md").read_text()
    written = (ROOT / "src" / "deglutenator" / "plain.py").read_text()
    for section in ("Better choices", "Left out", "Where these changes come from"):
        assert section in skill and section in written and section in check(site)
    rows = [line for line in skill.splitlines() if line.endswith("in wishes |")]
    assert rows and {wish for row in rows for wish in re.findall(r"`(\w+)`", row)} <= set(Wishes.model_fields)


def test_a_recipe_that_fails_is_not_handed_back(site: TestClient) -> None:
    told = check(site, ingredients=[item("2 cups flour", 0), *GOOD[1:]])
    assert told.startswith("NOT PASSED") and "may contain gluten (flour)" in told and "## Steps" not in told
    told = check(site, wishes={"vegan": True})
    assert told.startswith("NOT PASSED") and "may contain an animal product (butter)" in told


def test_amounts_that_look_off_come_back_with_a_warning(site: TestClient) -> None:
    told = check(site, steps=[step("Mix everything."), step("Bake for 25 minutes.")])
    assert "some amounts look off" in told and "No step says how much to use" in told and "## Steps" in told


def test_it_declines_what_it_has_no_method_for(site: TestClient) -> None:
    assert "won't guess" in use(site, "get_rules", {"dish": "other"})[0]
    assert "won't guess" in check(site, {"dish": "other"})
    assert "Too wet." in check(site, can_convert=False, cannot_reason="Too wet.")


def test_a_mistake_is_explained_so_the_assistant_can_fix_it(site: TestClient) -> None:
    for wishes, answer in (
        ({"pan": "bucket"}, "no pan called bucket"),
        ({"size": "servings"}, "Say how many servings"),
        ({"pan": "other"}, "Describe the dish"),
        ({"keto": True}, "keto"),
    ):
        told, wrong = use(site, "get_rules", wishes=wishes)
        assert wrong and answer in told
    for study in ({"servings": 10**9}, {"volume_cups": -1}, {"ingredients": ["x" * 301]}):
        assert use(site, "get_rules", study)[1]
    assert f"under {MAX_LINE}" in check(site, title="1" * (MAX_LINE + 1))


def test_other_websites_and_huge_requests_are_refused(site: TestClient) -> None:
    assert post(site, "tools/list", {"origin": "https://evil.example"}).status_code == 403
    assert post(site, "tools/list", {"origin": "https://chatgpt.com"}).status_code == 200
    assert site.post("/mcp", content=b"{" + b" " * MAX_BODY).status_code == 413
    assert site.get("/mcp").status_code == 405


def test_one_visitor_is_slowed_without_stopping_the_next(site: TestClient) -> None:
    def ask(visitor: str) -> Any:
        return post(site, "ping", {"x-forwarded-for": f"made-up, {visitor}"})

    assert {ask("203.0.113.1").status_code for _ in range(EACH)} == {200}
    refused = ask("203.0.113.1")
    assert refused.status_code == 429 and refused.headers["retry-after"] == "60"
    assert ask("203.0.113.2").status_code == 200


def test_everyone_together_has_a_limit_that_starts_again_each_minute() -> None:
    limit = Limit(each=2, everyone=3)
    assert [limit.allows(visitor) for visitor in "aaabc"] == [True, True, False, True, False]
    limit.started -= WINDOW
    assert limit.allows("a")


def test_the_tools_never_load_the_owners_sign_in() -> None:
    code = (
        "import sys, deglutenator.agents\n"
        "assert not {'deglutenator.' + n for n in ('app', 'chatgpt', 'vault')} & set(sys.modules)"
    )
    subprocess.run([sys.executable, "-c", code], check=True)  # noqa: S603


def test_the_tools_can_be_switched_off(tmp_path: Path) -> None:
    settings = Settings(data=tmp_path, knowledge=ROOT / "knowledge", agents=False)
    with TestClient(create_app(settings), headers=ACCEPT) as site:
        assert post(site, "tools/list").status_code == 404
        assert "AI assistant" not in site.get("/privacy/").text


def test_every_link_in_a_checked_recipe_works() -> None:
    result = Result(ok=True, vegan=False, recipe=recipe(), sources={"a": [("Purdue", "https://x.test/a b.pdf")]})
    assert "[Purdue](https://x.test/a%20b.pdf)" in plain.write(result)
