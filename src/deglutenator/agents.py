"""Two tools for other people's AI, over MCP: one hands out the rules, the other checks the finished recipe.

Their AI does all the writing. This part is given the knowledge base and nothing else, so it can't reach the
owner's ChatGPT sign-in, pages or password. A skill beside the tools tells an assistant that holds notes about its
cook how to use them without sending them.
"""

import json
from contextlib import AbstractAsyncContextManager
from pathlib import Path
from typing import Annotated, Any, Self
from urllib.parse import urlparse

from anyio import CapacityLimiter, to_thread
from mcp.extensions.skills.server import Skills
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp_types import ToolAnnotations
from pydantic import Field, model_validator
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.types import Receive, Scope, Send

from . import engine, plain
from .knowledge import Knowledge
from .schemas import MEANINGS, Analysis, Conversion, Dish, Method, Need, Style
from .visitors import WINDOW, Limit, visitor_of
from .wishes import Wishes

PATH = "/mcp"
# How an assistant that keeps notes about its client uses the tools, for the assistants that load skills.
SKILLS = Path(__file__).parent / "skills"
MAX_BODY = 48 * 1024
MAX_LINE, MAX_ITEMS = 600, 100
# ChatGPT and Claude call from their own servers, so many cooks can share one address.
EACH, EVERYONE = 60, 300
# These calls carry no cookie. A browser on any other site has no business here.
ORIGINS = {"https://chatgpt.com", "https://claude.ai"}
AS_WRITTEN = Wishes()

INSTRUCTIONS = """The Deglutenator turns a recipe into a gluten-free one with tested methods, and a vegan one if
the cook asks. You do the writing. These tools give you the rules and check your work.

1. Read the cook's recipe and study it, then call get_rules.
2. Write the new recipe by following the guide that comes back.
3. Call check_recipe with the same analysis and wishes, and your recipe. Fix what it finds and check again.
4. Show the cook the checked recipe that comes back. Don't reword it.

If you hold notes about the cook or their business, such as a profile or a voice guide, use them to pick the wishes
and to word your draft before check_recipe. Never send the notes, or anyone's name, health details or plans. If
the notes call a recipe private, ask before you send it. The tools check gluten and, for a vegan recipe, animal
products. They don't check other allergies: take those foods out yourself and say that nobody checked that. The
convert-recipe skill on this server has the details.

Only call a recipe checked by The Deglutenator after check_recipe has passed it. If you change anything afterwards,
check it again. Never say a recipe is safe for celiac disease."""
NEXT = """

What to do next: write the recipe in the shape check_recipe asks for, then call check_recipe with the same analysis
and wishes. Don't show the cook anything before it passes."""
REFUSED = (
    "NO TESTED METHOD. Tell the cook this, and don't offer your own version as one from The Deglutenator: {reason}"
)
FAILED = """NOT PASSED. Don't show this version. Fix every line below and check the whole recipe again. If it
fails a third time, tell the cook you couldn't make a version that passes."""
SLIPS = """PASSED as {kind}, but some amounts look off. Fix the lines under "Double-check these amounts" and check
once more. If they come back, show the cook the recipe below as it is, with that section."""
PASSED = """PASSED as {kind}. Show the cook the recipe below, word for word. Only for a printed card or a
customer's copy, you may leave out the reasons in brackets and the sections "Better choices", "Left out" and
"Where these changes come from". Then tell the cook separately what changed."""

Words = Annotated[str, Field(max_length=300)]


def _about(name: str) -> str:
    return " ".join(MEANINGS[name].split())


class Study(Analysis):
    """What the recipe is, and what its ingredients do."""

    # Anyone can send one, so everything has a limit.
    is_recipe: bool = True
    title: Words = Field(description="What the recipe is called, without anyone's name, such as Banana bread.")
    dish: Dish = Field(description=_about("dish"))
    styles: list[Style] = Field(description=_about("styles"), max_length=21)
    needs: list[Need] = Field(description=_about("needs"), max_length=9)
    method: Method = Field(description=_about("method"))
    oven_fahrenheit: int = Field(ge=0, le=600)
    egg_count: int = Field(ge=0, le=500)
    eggs_are_the_structure: bool = Field(description=_about("eggs_are_the_structure"))
    ingredients: list[Words] = Field(description=_about("ingredients"), max_length=MAX_ITEMS)
    servings: int = Field(description=_about("servings"), ge=0, le=500)
    pieces: int = Field(ge=0, le=2000)
    piece_name: Words
    pan: Words = Field(description=_about("pan") + " The description of get_rules lists them.")
    pan_count: int = Field(description=_about("pan_count"), ge=0, le=50)
    volume_cups: float = Field(description=_about("volume_cups"), ge=0, le=500)


class Draft(Conversion):
    """The rewritten recipe. The guide from get_rules explains every field."""

    # Some checks slow down steeply on one huge line, which no real recipe has.
    @model_validator(mode="after")
    def _believable(self) -> Self:
        waiting: list[Any] = [self.model_dump()]
        while waiting:
            value = waiting.pop()
            if isinstance(value, str) and len(value) > MAX_LINE:
                raise ValueError(f"Keep every text under {MAX_LINE} characters.")
            if isinstance(value, list) and len(value) > MAX_ITEMS:
                raise ValueError(f"Keep every list under {MAX_ITEMS} items.")
            if isinstance(value, dict | list):
                waiting += value.values() if isinstance(value, dict) else value
        return self


class Agents:
    """The tools, and the door in front of them."""

    def __init__(self, knowledge: Knowledge) -> None:
        self.knowledge = knowledge
        self.pans = {pan.id for pan in knowledge.book.pans}
        self.limit = Limit(EACH, EVERYONE)
        # One at a time, on a thread of its own, so a flood of slow recipes can't hold up the owner's pages.
        self.turn = CapacityLimiter(1)
        self.server = MCPServer(
            name="deglutenator", title="The Deglutenator", instructions=INSTRUCTIONS, log_level=None,
            subscriptions=False, extensions=[Skills(SKILLS)],
        )  # fmt: skip
        harmless = ToolAnnotations(
            read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
        )
        self.server.tool(
            title="Get the rules",
            description=(
                "Use this first, whenever a cook wants a recipe made gluten-free or vegan. Study the recipe and "
                "send what you found. It returns the tested rules, size, pan and brands for that dish, and a "
                f"guide to writing the new recipe. PANS: {', '.join(pan.id for pan in knowledge.book.pans)}."
            ),
            annotations=harmless, structured_output=False,
        )(self.get_rules)  # fmt: skip
        self.server.tool(
            title="Check a recipe",
            description=(
                "Use this after get_rules, on every recipe you write with its rules. It looks for leftover "
                "gluten, animal products in a vegan recipe, lost ingredients and amounts that don't add up. It "
                "returns what to fix, or the checked recipe to show the cook."
            ),
            annotations=harmless, structured_output=False,
        )(self.check_recipe)  # fmt: skip
        self.app = self.server.streamable_http_app(
            streamable_http_path=PATH, json_response=True, stateless_http=True, max_request_body_size=MAX_BODY,
            transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
        )  # fmt: skip

    def running(self) -> AbstractAsyncContextManager[None]:
        return self.server.session_manager.run()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        request = Request(scope)
        origin = request.headers.get("origin", "")
        if origin and origin not in ORIGINS and urlparse(origin).netloc != request.headers.get("host"):
            await PlainTextResponse("That request came from another site.", 403)(scope, receive, send)
        elif not self.limit.allows(visitor_of(request)):
            wait = {"Retry-After": str(WINDOW)}
            await PlainTextResponse("Too many requests. Wait a minute.", 429, wait)(scope, receive, send)
        else:
            await self.app(scope, receive, send)

    async def get_rules(self, analysis: Study, wishes: Wishes = AS_WRITTEN) -> str:
        return await to_thread.run_sync(self._rules, analysis, wishes, limiter=self.turn)

    async def check_recipe(self, analysis: Study, recipe: Draft, wishes: Wishes = AS_WRITTEN) -> str:
        return await to_thread.run_sync(self._check, analysis, recipe, wishes, limiter=self.turn)

    def _prepare(self, analysis: Study, wishes: Wishes) -> engine.Job:
        unknown = {analysis.pan, wishes.pan} - self.pans - {"", "same", "other"}
        if unknown:
            raise ToolError(f"There's no pan called {' or '.join(sorted(unknown))}. Use an id from PANS.")
        return engine.prepare(self.knowledge, analysis, wishes)

    def _rules(self, analysis: Study, wishes: Wishes) -> str:
        try:
            job = self._prepare(analysis, wishes)
        except engine.NoMethod as reason:
            return REFUSED.format(reason=reason)
        facts = json.dumps(engine.brief(job), ensure_ascii=False)
        return f"{engine.guide(self.knowledge, wishes)}\n\nTHE JOB\n\n{facts}{NEXT}"

    def _check(self, analysis: Study, recipe: Draft, wishes: Wishes) -> str:
        try:
            job = self._prepare(analysis, wishes)
        except engine.NoMethod as reason:
            return REFUSED.format(reason=reason)
        if not recipe.can_convert:
            return REFUSED.format(reason=recipe.cannot_reason or engine.NO_METHOD)
        found, slips = engine.review(self.knowledge, job, recipe)
        if found:
            return "\n- ".join([FAILED, *found, *slips])
        result = engine.finish(self.knowledge, job, recipe, slips)
        verdict = (SLIPS if slips else PASSED).format(kind=plain.kind(result))
        return f"{verdict}\n\n{plain.write(result)}"
