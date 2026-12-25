"""The website: one page for recipes, one for settings, and a password in front of both."""

import asyncio
import contextlib
import json
import os
import re
import secrets
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
import yaml
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, RedirectResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles
from starlette.templating import Jinja2Templates

from . import amounts, engine, footer, images
from .chatgpt import ChatGPT, ChatGPTError
from .knowledge import METHODS, Knowledge
from .pans import MATERIAL_NAMES
from .schemas import Step
from .vault import MIN_PASSWORD, Vault, WrongPassword
from .wishes import Wishes

HERE = Path(__file__).parent
MAX_BODY = images.MAX_BYTES + 1024 * 1024
SESSION_SECONDS = 30 * 24 * 3600
METHOD_NAMES = {"oven": "Oven", "air_fryer": "Air fryer", "stovetop": "Stovetop", "slow_cooker": "Slow cooker"}
HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'self'; script-src 'self'; font-src 'self'; img-src 'self'; "
        "connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
    ),
    "Referrer-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
    "X-Robots-Tag": "noindex, nofollow",
    "Permissions-Policy": "geolocation=(), microphone=()",
}
SIZE_NAMES = {
    "same": "As written", "half": "Half", "double": "Double", "triple": "Triple", "servings": "Servings",
    "pieces": "Pieces",
}  # fmt: skip
templates = Jinja2Templates(directory=HERE / "templates")


def amount_parts(step: Step) -> list[tuple[str, bool]]:
    """A step's text cut into pieces, with True for each amount, so the page can make amounts stand out."""
    found = sorted({use.amount for use in step.uses if amounts.read(use.amount)}, key=len, reverse=True)
    if not found:
        return [(step.text, False)]
    cut = re.split("(" + "|".join(rf"(?<![\w/]){re.escape(text)}(?![\w/])" for text in found) + ")", step.text)
    return [(text, text in found) for text in cut if text]


templates.env.filters["amount_parts"] = amount_parts


@dataclass
class Settings:
    data: Path
    knowledge: Path
    techniques: Path | None = None
    footer: Path = Path("footer.json")
    allow_setup: bool = False
    secure_cookie: bool = True
    model: str = ""

    @classmethod
    def from_env(cls) -> "Settings":
        env = os.environ.get
        techniques = env("DEGLUTENATOR_TECHNIQUES")
        return cls(
            data=Path(env("LINDBLUM_DATA") or env("DEGLUTENATOR_DATA") or "data"),
            knowledge=Path(env("DEGLUTENATOR_KNOWLEDGE") or "knowledge"),
            techniques=Path(techniques) if techniques else None,
            footer=Path(env("DEGLUTENATOR_FOOTER") or "footer.json"),
            allow_setup=env("DEGLUTENATOR_SETUP") == "1",
            secure_cookie=env("DEGLUTENATOR_HTTP") != "1",
            model=env("DEGLUTENATOR_MODEL", ""),
        )


@dataclass
class Door:
    """Signed-in browsers, and a brake on password guessing. Both are forgotten on restart.

    Each visitor has their own brake, so a stranger's wrong guesses don't lock the owner out.
    """

    sessions: dict[str, float] = field(default_factory=dict)
    failures: dict[str, tuple[int, float]] = field(default_factory=dict)

    def enter(self, visitor: str) -> str:
        self.failures.pop(visitor, None)
        token = secrets.token_urlsafe(32)
        self.sessions[token] = time.time() + SESSION_SECONDS
        return token

    def knows(self, token: str) -> bool:
        return self.sessions.get(token, 0) > time.time()

    def leave(self, token: str) -> None:
        self.sessions.pop(token, None)

    def must_wait(self, visitor: str) -> bool:
        return self.failures.get(visitor, (0, 0.0))[1] > time.time()

    def fail(self, visitor: str) -> None:
        """Five free tries, then a wait that doubles from 15 seconds up to 15 minutes."""
        tries = self.failures.pop(visitor, (0, 0.0))[0] + 1
        wait = min(15 * 2 ** (tries - 5), 900) if tries >= 5 else 0
        self.failures[visitor] = (tries, time.time() + wait)
        if len(self.failures) > 10_000:
            self.failures.pop(next(iter(self.failures)))


def visitor_of(request: Request) -> str:
    """The address the nearest proxy saw. Earlier entries in the header can be made up, so they're ignored."""
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[-1].strip()
    return forwarded or (request.client.host if request.client else "")


class Guard(BaseHTTPMiddleware):
    """Security headers on every answer; size and same-site checks on every form."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        refusal = self._refuse(request) if request.method == "POST" else None
        response = refusal or await call_next(request)
        response.headers.update(HEADERS)
        if not request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @staticmethod
    def _refuse(request: Request) -> Response | None:
        length = request.headers.get("content-length", "")
        if not length.isdigit():
            return PlainTextResponse("The form's size is missing.", 411)
        if int(length) > MAX_BODY:
            return PlainTextResponse("That upload is too large.", 413)
        if urlparse(request.headers.get("origin", "")).netloc != request.headers.get("host"):
            return PlainTextResponse("That form came from another site.", 403)
        return None


class Site:
    def __init__(self, settings: Settings, http: httpx.AsyncClient | None = None) -> None:
        self.settings = settings
        self.knowledge = Knowledge(settings.knowledge, settings.techniques)
        self.footer = footer.load(settings.footer)
        self.vault = Vault(settings.data / "vault.json")
        self.http = http or httpx.AsyncClient(timeout=httpx.Timeout(30, read=240))
        self.chatgpt = ChatGPT(self.vault, self.http, settings.model)
        self.door = Door()
        self.busy = asyncio.Semaphore(2)
        self.unlocking = asyncio.Lock()
        self.testing: asyncio.Task[None] | None = None
        self.cookie = "__Host-deglutenator" if settings.secure_cookie else "deglutenator"

    # Helpers

    def inside(self, request: Request) -> bool:
        return self.vault.is_open and self.door.knows(request.cookies.get(self.cookie, ""))

    def show(self, request: Request, page: str, status: int = 200, **values: Any) -> Response:
        shared = {
            "inside": self.inside(request),
            "methods": METHOD_NAMES,
            "sizes": SIZE_NAMES,
            "pan_groups": self.knowledge.book.groups(),
            "materials": MATERIAL_NAMES,
            "connected": self.chatgpt.connected,
            "footer": self.footer,
        }
        return templates.TemplateResponse(request, page, {**shared, **values}, status_code=status)

    def home(self, request: Request, status: int = 200, **values: Any) -> Response:
        start = {"text": "", "wishes": Wishes(), "result": None, "error": "", "unsure": None}
        return self.show(request, "home.html", status, **{**start, **values})

    def let_in(self, request: Request) -> Response:
        response = RedirectResponse("/" if self.chatgpt.connected else "/settings", 303)
        response.set_cookie(
            self.cookie, self.door.enter(visitor_of(request)), max_age=SESSION_SECONDS, path="/", httponly=True,
            secure=self.settings.secure_cookie, samesite="strict",
        )  # fmt: skip
        return response

    # Password

    async def index(self, request: Request) -> Response:
        if self.inside(request):
            return self.home(request)
        if not self.vault.exists:
            return self.show(request, "door.html", setup=self.settings.allow_setup, missing=True, error="")
        return self.show(request, "door.html", setup=False, missing=False, error="")

    async def setup(self, request: Request) -> Response:
        if not self.settings.allow_setup or self.vault.exists:
            return self.show(request, "missing.html", 404)
        form = await request.form()
        password = str(form.get("password", ""))
        error = ""
        if password != str(form.get("again", "")):
            error = "The two passwords don't match."
        elif len(password) < MIN_PASSWORD:
            error = f"Use at least {MIN_PASSWORD} characters."
        if error:
            return self.show(request, "door.html", 400, setup=True, missing=True, error=error)
        await run_in_threadpool(self.vault.create, password)
        return self.let_in(request)

    async def login(self, request: Request) -> Response:
        def refuse(message: str, status: int) -> Response:
            return self.show(request, "door.html", status, setup=False, missing=False, error=message)

        if not self.vault.exists:
            return RedirectResponse("/", 303)
        visitor = visitor_of(request)
        async with self.unlocking:
            if self.door.must_wait(visitor):
                return refuse("Too many tries. Wait a while, then try again.", 429)
            password = str((await request.form()).get("password", ""))
            try:
                await run_in_threadpool(self.vault.open, password)
            except WrongPassword:
                self.door.fail(visitor)
                return refuse("That password isn't right.", 401)
        return self.let_in(request)

    async def logout(self, request: Request) -> Response:
        self.door.leave(request.cookies.get(self.cookie, ""))
        if not any(self.door.knows(token) for token in self.door.sessions):
            self.vault.close()
        response = RedirectResponse("/", 303)
        response.delete_cookie(self.cookie, path="/", secure=self.settings.secure_cookie, httponly=True)
        return response

    # Recipes

    async def convert(self, request: Request) -> Response:
        if not self.inside(request):
            return RedirectResponse("/", 303)
        form = await request.form()
        wishes = Wishes.from_form(form, METHODS, {pan.id for pan in self.knowledge.book.pans})
        chosen: dict[str, Any] = {"text": str(form.get("text", "")), "wishes": wishes}
        try:
            if request.url.path == "/photo":
                return await self._photo(request, form.get("photo"), chosen)
            async with self.busy:
                result = await engine.convert(self.chatgpt, self.knowledge, chosen["text"], wishes)
        except (ChatGPTError, images.BadPhoto) as error:
            return self.home(request, 400, **chosen, error=str(error))
        return self.home(request, **chosen, result=result)

    async def _photo(self, request: Request, photo: object, chosen: dict[str, Any]) -> Response:
        raw = await photo.read() if isinstance(photo, UploadFile) else b""
        data_url = await run_in_threadpool(images.to_data_url, raw)
        async with self.busy:
            seen = await engine.read_photo(self.chatgpt, data_url)
        if not seen.is_recipe:
            return self.home(request, 400, **chosen, error="I couldn't find a recipe in that photo.")
        return self.home(request, **{**chosen, "text": seen.text}, unsure=seen.unsure)

    # Settings

    def _settings(self, request: Request, status: int = 200, **values: Any) -> Response:
        file = self.settings.data / "last-test.json"
        report = json.loads(file.read_text("utf-8")) if file.exists() else None
        running = bool(self.testing and not self.testing.done())
        base = {"email": self.chatgpt.account.get("email", ""), "link": "", "error": "", "notice": ""}
        return self.show(
            request, "settings.html", status, **{**base, "report": report, "running": running, **values}
        )

    async def settings_page(self, request: Request) -> Response:
        return self._settings(request) if self.inside(request) else RedirectResponse("/", 303)

    async def settings_action(self, request: Request) -> Response:
        if not self.inside(request):
            return RedirectResponse("/", 303)
        action = request.path_params["action"]
        if action == "connect":
            return self._settings(request, link=self.chatgpt.begin())
        if action == "finish":
            try:
                await self.chatgpt.finish(str((await request.form()).get("address", "")))
            except ChatGPTError as error:
                return self._settings(request, 400, error=str(error))
            except httpx.HTTPError:
                return self._settings(request, 502, error="I couldn't reach OpenAI. Try again in a minute.")
            return self._settings(request, notice="ChatGPT is connected. You can convert a recipe now.")
        if action == "disconnect":
            sure = await self.chatgpt.disconnect()
            note = "ChatGPT is disconnected."
            if not sure:
                note += " OpenAI didn't confirm it, so also disconnect the app in ChatGPT settings."
            return self._settings(request, notice=note)
        if action == "test":
            if not self.testing or self.testing.done():
                self.testing = asyncio.create_task(self._run_tests())
            return RedirectResponse("/settings", 303)
        return self.show(request, "missing.html", 404)

    async def _run_tests(self) -> None:
        """Convert every test recipe, with vegan off and on, and keep a report."""
        file = self.settings.knowledge / "test-recipes.yml"
        recipes = yaml.safe_load(file.read_text("utf-8"))["recipes"]
        report: dict[str, Any] = {"total": len(recipes) * 2, "started": time.time(), "results": []}
        out = self.settings.data / "last-test.json"
        for recipe in recipes:
            for vegan in (False, True):
                wishes = Wishes(vegan=vegan, **{k: v for k, v in recipe.items() if k in Wishes.model_fields})
                entry: dict[str, Any] = {"name": recipe["name"], "vegan": vegan}
                try:
                    async with self.busy:
                        result = await engine.convert(self.chatgpt, self.knowledge, recipe["text"], wishes)
                    expected = recipe.get("vegan_expect" if vegan else "expect", "converted")
                    entry |= {
                        "ok": ("converted" if result.ok else "declined") == expected,
                        "got": result.model_dump(),
                    }
                except ChatGPTError as error:
                    entry |= {"ok": False, "got": {"message": str(error)}}
                report["results"].append(entry)
                out.write_text(json.dumps(report, ensure_ascii=False, indent=1), "utf-8")

    async def privacy(self, request: Request) -> Response:
        return self.show(request, "privacy.html")

    async def health(self, request: Request) -> Response:
        return JSONResponse({"ok": True})

    async def missing(self, request: Request, error: Exception) -> Response:
        return self.show(request, "missing.html", 404)


def create_app(settings: Settings | None = None, http: httpx.AsyncClient | None = None) -> Starlette:
    site = Site(settings or Settings.from_env(), http)

    @contextlib.asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncIterator[None]:
        yield
        if site.testing:
            site.testing.cancel()
        await site.http.aclose()

    app = Starlette(
        routes=[
            Route("/", site.index),
            Route("/setup", site.setup, methods=["POST"]),
            Route("/login", site.login, methods=["POST"]),
            Route("/logout", site.logout, methods=["POST"]),
            Route("/convert", site.convert, methods=["POST"]),
            Route("/photo", site.convert, methods=["POST"]),
            Route("/settings", site.settings_page),
            Route("/settings/{action}", site.settings_action, methods=["POST"]),
            Route("/privacy/", site.privacy),
            Route("/healthz", site.health),
            Mount("/static", StaticFiles(directory=HERE / "static")),
        ],
        middleware=[Middleware(Guard)],
        exception_handlers={404: site.missing},
        lifespan=lifespan,
    )
    app.state.site = site
    return app
