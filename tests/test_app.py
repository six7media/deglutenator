"""The whole site against a stand-in for OpenAI: password, sign-in, photo, conversion."""

import asyncio
import io
import json
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from PIL import Image
from starlette.testclient import TestClient

from deglutenator.app import Settings, create_app
from deglutenator.schemas import Transcript

from .conftest import ROOT, analysis, recipe

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PASSWORD = "correct horse battery"
ORIGIN = {"origin": "http://testserver"}


class OpenAI:
    """Answers the few addresses the app calls."""

    def __init__(self) -> None:
        self.nonce = ""
        self.scope = "openid email offline_access resource.invoke chatgpt.tokens.use.direct"
        self.requests: list[dict[str, Any]] = []
        self.refreshed = 0
        self.expires_in = 3600
        self.fail = ""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if self.fail == "network":
            raise httpx.ConnectError("no route")
        if path == "/.well-known/jwks.json":
            jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key()))
            return httpx.Response(200, json={"keys": [{**jwk, "kid": "k1", "alg": "RS256", "use": "sig"}]})
        if path.endswith("/oauth/token"):
            form = parse_qs(request.content.decode())
            if form["grant_type"] == ["refresh_token"]:
                self.refreshed += 1
                if self.fail == "refresh":
                    return httpx.Response(400, json={"error": "invalid_grant"})
            now = int(time.time())
            claims = {
                "iss": "https://auth.openai.com",
                "aud": "oaiapp_1",
                "sub": "user-1",
                "email": "cook@example.com",
                "iat": now,
                "exp": now + 600,
                "nonce": self.nonce,
            }
            token = jwt.encode(claims, KEY, algorithm="RS256", headers={"kid": "k1"})
            return httpx.Response(
                200,
                json={
                    "access_token": "at-secret",
                    "refresh_token": "rt-secret",
                    "id_token": token,
                    "expires_in": self.expires_in,
                    "scope": self.scope,
                },
            )
        if path == "/v1/models":
            return httpx.Response(200, json={"models": [{"slug": "gpt-6.2-sol", "visibility": "list"}]})
        if path == "/v1/responses":
            if self.fail:
                return httpx.Response(429, json={"error": {"code": self.fail}})
            body = json.loads(request.content)
            self.requests.append(body)
            name = body["text"]["format"]["name"]
            text = {
                "analysis": analysis().model_dump_json(),
                "conversion": recipe().model_dump_json(),
                "transcript": Transcript(
                    is_recipe=True, text="2 cups flour", unsure=["The sugar"]
                ).model_dump_json(),
            }[name]
            events = [
                {"type": "response.output_text.delta", "delta": text[:9]},
                {"type": "response.output_text.delta", "delta": text[9:]},
                {"type": "response.completed"},
            ]
            return httpx.Response(200, text="".join(f"data: {json.dumps(e)}\n\n" for e in events))
        return httpx.Response(200)


@pytest.fixture
def openai() -> OpenAI:
    return OpenAI()


@pytest.fixture
def site(tmp_path: Path, openai: OpenAI) -> Iterator[TestClient]:
    settings = Settings(
        data=tmp_path,
        knowledge=ROOT / "knowledge",
        footer=ROOT / "footer.json",
        allow_setup=True,
        secure_cookie=False,
    )
    http = httpx.AsyncClient(transport=httpx.MockTransport(openai))
    with TestClient(create_app(settings, http), headers=ORIGIN) as client:
        yield client


def set_up(site: TestClient) -> None:
    assert site.post("/setup", data={"password": PASSWORD, "again": PASSWORD}).status_code == 200


def connect(site: TestClient, openai: OpenAI, **changes: str) -> Any:
    page = site.post("/settings/connect", data={"x": "1"}).text
    link = page.split('class="go" href="')[1].split('"')[0].replace("&amp;", "&")
    query = {k: v[0] for k, v in parse_qs(urlparse(link).query).items()}
    openai.nonce = changes.get("nonce", query["nonce"])
    state = changes.get("state", query["state"])
    back = f"http://127.0.0.1:1455/auth/callback?code=c1&client_id=oaiapp_1&state={state}"
    return site.post("/settings/finish", data={"address": back})


def test_everything_is_locked_until_the_owner_signs_in(site: TestClient) -> None:
    set_up(site)
    site.cookies.clear()
    assert "Paste the recipe" not in site.get("/").text
    assert "Connect ChatGPT" not in site.get("/settings").text
    for path in ("/convert", "/photo", "/settings/connect", "/tests/start"):
        assert site.post(path, data={"text": "x"}, follow_redirects=False).status_code == 303
    assert site.post("/login", data={"password": "wrong password!"}).status_code == 401
    assert site.post("/login", data={"password": PASSWORD}).status_code == 200
    assert "Drop your recipe" in site.get("/").text


def test_setup_works_once_and_only_when_allowed(site: TestClient, tmp_path: Path) -> None:
    assert site.post("/setup", data={"password": "short", "again": "short"}).status_code == 400
    set_up(site)
    assert site.post("/setup", data={"password": PASSWORD, "again": PASSWORD}).status_code == 404
    closed = Settings(data=tmp_path / "other", knowledge=ROOT / "knowledge", secure_cookie=False)
    with TestClient(create_app(closed), headers=ORIGIN) as other:
        assert other.post("/setup", data={"password": PASSWORD, "again": PASSWORD}).status_code == 404


def test_password_guessing_is_slowed(site: TestClient) -> None:
    set_up(site)
    for _ in range(5):
        site.post("/login", data={"password": "nope nope nope"})
    assert site.post("/login", data={"password": PASSWORD}).status_code == 429
    someone_else = {"x-forwarded-for": "made-up, 203.0.113.9"}
    assert site.post("/login", data={"password": PASSWORD}, headers=someone_else).status_code == 200


def test_forms_from_other_sites_and_huge_uploads_are_refused(site: TestClient) -> None:
    assert (
        site.post("/login", data={"password": "x"}, headers={"origin": "https://evil.example"}).status_code == 403
    )
    assert site.post("/login", content=b"", headers={"content-length": "99999999"}).status_code == 413


def test_a_full_conversion_on_the_owners_plan(site: TestClient, openai: OpenAI, tmp_path: Path) -> None:
    set_up(site)
    assert "ChatGPT is connected" in connect(site, openai).text
    stored = (tmp_path / "vault.json").read_text()
    assert "secret" not in stored and "cook@example.com" not in stored
    assert (tmp_path / "vault.json").stat().st_mode & 0o077 == 0
    page = site.post("/convert", data={"text": "Muffins", "method": "same"}).text
    assert "gluten-free flour blend with xanthan gum" in page and "King Arthur Baking" in page
    sent = openai.requests[0]
    assert sent["store"] is False and sent["stream"] is True and "Muffins" not in sent["instructions"]


def test_a_photo_becomes_text_to_check(site: TestClient, openai: OpenAI) -> None:
    set_up(site)
    connect(site, openai)
    out = io.BytesIO()
    Image.new("RGB", (3000, 200), "white").save(out, "PNG")
    page = site.post("/photo", data={"vegan": "on"}, files={"photo": ("r.png", out.getvalue())}).text
    assert (
        "Check what I read" in page
        and "2 cups flour</textarea>" in page
        and "The sugar" in page
        and " checked" in page
    )
    assert openai.requests[0]["input"][0]["content"][0]["image_url"].startswith("data:image/jpeg;base64,")
    assert "isn&#39;t a photo" in site.post("/photo", files={"photo": ("r.png", b"<svg/>")}).text


def test_a_sign_in_that_does_not_match_is_refused(site: TestClient, openai: OpenAI) -> None:
    set_up(site)
    assert "doesn&#39;t match" in connect(site, openai, state="other").text
    assert "didn&#39;t match" in connect(site, openai, nonce="other").text
    openai.scope = "openid email"
    assert "didn&#39;t allow" in connect(site, openai).text


def test_tokens_refresh_and_a_dead_sign_in_is_explained(site: TestClient, openai: OpenAI) -> None:
    set_up(site)
    openai.expires_in = 10
    connect(site, openai)
    site.post("/convert", data={"text": "Muffins"})
    assert openai.refreshed == 2
    openai.fail = "refresh"
    assert "Connect it again" in site.post("/convert", data={"text": "Muffins"}).text


def test_a_used_up_plan_is_explained(site: TestClient, openai: OpenAI) -> None:
    set_up(site)
    connect(site, openai)
    openai.fail = "subscription_sharing_usage_limit_exceeded"
    assert "used up" in site.post("/convert", data={"text": "Muffins"}).text


def test_a_lost_connection_is_explained(site: TestClient, openai: OpenAI) -> None:
    set_up(site)
    connect(site, openai)
    openai.fail = "network"
    page = site.post("/convert", data={"text": "My muffins"})
    assert page.status_code == 400 and "Try again in a minute" in page.text and "My muffins" in page.text


def test_recipe_text_cannot_add_markup(site: TestClient) -> None:
    set_up(site)
    page = site.post("/convert", data={"text": "</textarea><script>alert(1)</script>"}).text
    assert "<script>alert" not in page


def test_signing_out_locks_the_vault(site: TestClient) -> None:
    set_up(site)
    site.post("/logout", data={"x": "1"})
    assert "Your recipe" not in site.get("/").text


def test_an_expired_or_made_up_session_is_refused(site: TestClient) -> None:
    set_up(site)
    door = site.app.state.site.door  # type: ignore[attr-defined]
    door.sessions = dict.fromkeys(door.sessions, 0.0)
    assert "Your recipe" not in site.get("/").text
    site.cookies.set("deglutenator", "made-up")
    assert "Your recipe" not in site.get("/").text


def test_the_recipe_tests_run_from_their_own_page(site: TestClient, openai: OpenAI) -> None:
    set_up(site)
    assert "Connect ChatGPT</a> first" in site.get("/tests").text
    connect(site, openai)
    assert "Not run yet" in site.get("/tests").text
    site.app.state.site.busy = asyncio.Semaphore(0)  # type: ignore[attr-defined]  # Holds the first test.
    page = site.post("/tests/start", data={"x": "1"}).text
    assert "Running now" in page and "Stop the tests" in page and 'class="on">running' in page
    page = site.post("/tests/stop", data={"x": "1"}).text
    assert "Stopped early" in page and "You stopped it." in page and "Try again" in page
    assert site.post("/tests/nope", data={"x": "1"}).status_code == 404
    site.post("/tests/resume", data={"x": "1"})
    site.post("/logout", data={"x": "1"})
    site.post("/login", data={"password": PASSWORD})
    assert "You signed out" in site.get("/tests").text


def test_health_and_headers(site: TestClient) -> None:
    answer = site.get("/healthz")
    assert answer.json() == {"ok": True}
    assert "default-src 'none'" in answer.headers["content-security-policy"]
    assert "noindex" in answer.headers["x-robots-tag"]
    assert site.get("/nope").status_code == 404


def test_every_page_ends_with_the_footer_and_links_to_privacy(site: TestClient) -> None:
    for path in ("/", "/nope", "/privacy/"):
        page = site.get(path).text
        assert page.count("data-site-footer") == 1
        assert 'href="https://six7media.net/">six7 Media LLC</a>' in page
        assert 'href="https://github.com/six7media/deglutenator">Free &amp; open-source GPLv3 project</a>' in page
        assert 'href="/privacy/">Privacy</a>' in page
    assert "<title>Privacy" in site.get("/privacy/").text


def test_a_self_hoster_can_turn_the_footer_off(tmp_path: Path) -> None:
    (tmp_path / "footer.json").write_text('{"mode": "none"}')
    settings = Settings(data=tmp_path, knowledge=ROOT / "knowledge", footer=tmp_path / "footer.json")
    with TestClient(create_app(settings)) as client:
        assert "data-site-footer" not in client.get("/").text
