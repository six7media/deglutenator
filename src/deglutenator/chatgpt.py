"""Sign in with ChatGPT, and AI requests on the owner's ChatGPT plan. No API key is involved.

Written from https://developers.openai.com/siwc/token-sharing-open-source. OpenAI sends the browser back to
127.0.0.1, which a hosted app can't receive, so the owner pastes that address into the app instead.
"""

import asyncio
import base64
import hashlib
import json
import secrets
import time
import uuid
from typing import Any, TypeVar
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
import jwt
from pydantic import BaseModel, ValidationError

from .vault import Vault

T = TypeVar("T", bound=BaseModel)
ISSUER = "https://auth.openai.com"
AUTHORIZE = f"{ISSUER}/api/accounts/authorize"
TOKEN = f"{ISSUER}/api/accounts/oauth/token"
REVOKE = f"{ISSUER}/api/accounts/oauth/revoke"
JWKS = f"{ISSUER}/.well-known/jwks.json"
API = "https://api.openai.com/v1"
CALLBACK = "http://127.0.0.1:1455/auth/callback"
PLAN_SCOPE = "chatgpt.tokens.use.direct"
SCOPES = f"openid profile email offline_access resource.invoke {PLAN_SCOPE}"
PREFERRED_MODELS = ("gpt-6.2-sol", "gpt-6.1-sol", "gpt-6-sol")
SPENT_TOKENS = {
    "invalid_grant", "invalid_refresh_token", "token_expired", "refresh_token_expired",
    "refresh_token_invalidated", "refresh_token_reused",
}  # fmt: skip


class ChatGPTError(Exception):
    """A problem worded for the person using the app."""


class NeedsSignIn(ChatGPTError):
    pass


class LimitReached(ChatGPTError):
    pass


def _error_code(response: httpx.Response) -> str:
    try:
        error = response.json().get("error", "")
    except (ValueError, AttributeError):
        return ""
    return str(error.get("code") or "") if isinstance(error, dict) else str(error)


def _explain(code: str, status: int = 0) -> ChatGPTError:
    if code == "subscription_sharing_usage_limit_exceeded":
        return LimitReached("Your ChatGPT plan's limit for this app is used up. Check Usage in ChatGPT settings.")
    if code == "subscription_sharing_user_not_eligible":
        return ChatGPTError("OpenAI says this ChatGPT account can't be used by other apps.")
    if status == 401 or code == "subscription_sharing_invalid_user":
        return NeedsSignIn("Your ChatGPT connection ended. Connect it again in Settings.")
    detail = code or (f"error {status}" if status else "no answer")
    return ChatGPTError(f"ChatGPT couldn't finish that ({detail}). Try again in a minute.")


class ChatGPT:
    def __init__(self, vault: Vault, http: httpx.AsyncClient, model: str = "") -> None:
        self.vault, self.http, self.model = vault, http, model
        self._pending: dict[str, str] = {}
        self._lock = asyncio.Lock()

    @property
    def account(self) -> dict[str, Any]:
        account: dict[str, Any] = self.vault.data.get("account", {})
        return account

    @property
    def connected(self) -> bool:
        return bool(self.account.get("refresh_token")) and PLAN_SCOPE in self.account.get("scopes", [])

    def begin(self) -> str:
        """The OpenAI address that starts a sign-in."""
        if "host_id" not in self.vault.data:
            self.vault.data["host_id"] = f"urn:uuid:{uuid.uuid4()}"
            self.vault.save()
        verifier = secrets.token_urlsafe(64)
        digest = hashlib.sha256(verifier.encode()).digest()
        known = self.account.get("client_id", "")
        self._pending = {
            "state": secrets.token_urlsafe(32),
            "nonce": secrets.token_urlsafe(32),
            "verifier": verifier,
            "client_id": known,
        }
        query = {
            "client_id": known or "dynamic_agent_client",
            "ext_agent_host_id": self.vault.data["host_id"],
            "response_type": "code",
            "redirect_uri": CALLBACK,
            "scope": SCOPES,
            "resource": API,
            "state": self._pending["state"],
            "nonce": self._pending["nonce"],
            "code_challenge_method": "S256",
            "code_challenge": base64.urlsafe_b64encode(digest).rstrip(b"=").decode(),
        }
        if not known:
            query["agent_name_hint"] = "The Deglutenator"
        return f"{AUTHORIZE}?{urlencode(query)}"

    async def finish(self, address: str) -> None:
        """Complete the sign-in from the address the browser ended on."""
        pending = self._pending
        answer = {k: v[0] for k, v in parse_qs(urlparse(address.strip()).query).items()}
        if not pending or not secrets.compare_digest(answer.get("state", ""), pending["state"]):
            raise ChatGPTError("That address doesn't match this sign-in. Start again with Continue with ChatGPT.")
        self._pending = {}
        if "error" in answer:
            raise ChatGPTError("The sign-in was cancelled in ChatGPT.")
        client_id = answer.get("client_id") or pending["client_id"]
        if not client_id or client_id == "dynamic_agent_client" or "code" not in answer:
            raise ChatGPTError("That address is incomplete. Copy all of it, then start again.")
        if pending["client_id"] and client_id != pending["client_id"]:
            raise ChatGPTError("That sign-in belongs to a different connection. Start again.")
        form = {
            "grant_type": "authorization_code",
            "client_id": client_id,
            "code": answer["code"],
            "code_verifier": pending["verifier"],
            "redirect_uri": CALLBACK,
            "resource": API,
        }
        response = await self.http.post(TOKEN, data=form)
        if response.status_code != 200:
            raise ChatGPTError("OpenAI didn't accept that sign-in. Codes expire quickly, so start again.")
        tokens = response.json()
        identity = await self._verify(tokens.get("id_token", ""), client_id, pending["nonce"])
        if self.account.get("subject") not in (None, identity["sub"]):
            raise ChatGPTError("That is a different ChatGPT account. Disconnect the current one first.")
        self.vault.data["account"] = {
            "client_id": client_id,
            "subject": identity["sub"],
            "email": identity.get("email", ""),
        }
        self._keep(tokens)
        if not self.connected:
            raise ChatGPTError("You signed in, but didn't allow the app to use your ChatGPT plan. Try again.")

    async def _verify(self, id_token: str, client_id: str, nonce: str) -> dict[str, Any]:
        try:
            keys = jwt.PyJWKSet.from_dict((await self.http.get(JWKS)).json())
            key = keys[jwt.get_unverified_header(id_token)["kid"]]
            claims: dict[str, Any] = jwt.decode(
                id_token, key, algorithms=["RS256"], audience=client_id, issuer=ISSUER, leeway=60,
                options={"require": ["exp", "iat", "sub", "aud", "iss"]},
            )  # fmt: skip
        except (jwt.PyJWTError, KeyError, ValueError) as error:
            raise ChatGPTError("OpenAI's answer couldn't be verified. Start again.") from error
        if not secrets.compare_digest(str(claims.get("nonce", "")), nonce):
            raise ChatGPTError("OpenAI's answer didn't match this sign-in. Start again.")
        return claims

    def _keep(self, tokens: dict[str, Any]) -> None:
        account = self.vault.data["account"]
        account["access_token"] = tokens["access_token"]
        account["expires_at"] = time.time() + float(tokens.get("expires_in", 3600))
        account["refresh_token"] = tokens.get("refresh_token") or account.get("refresh_token", "")
        if "scope" in tokens or "scopes" not in account:
            account["scopes"] = str(tokens.get("scope", "")).split()
        self.vault.save()

    async def _token(self) -> str:
        async with self._lock:
            if not self.connected:
                raise NeedsSignIn("Connect your ChatGPT account in Settings first.")
            account = self.account
            if account["expires_at"] - time.time() < 300:
                form = {
                    "grant_type": "refresh_token",
                    "client_id": account["client_id"],
                    "refresh_token": account["refresh_token"],
                    "resource": API,
                }
                response = await self.http.post(TOKEN, data=form)
                if response.status_code == 200:
                    self._keep(response.json())
                elif _error_code(response) in SPENT_TOKENS:
                    self._forget()
                    raise NeedsSignIn("Your ChatGPT connection ended. Connect it again in Settings.")
                else:
                    raise _explain(_error_code(response))
            return str(self.account["access_token"])

    def _forget(self) -> None:
        """Drop the tokens but keep the registration, so signing in again reuses it."""
        kept = {k: v for k, v in self.account.items() if k in ("client_id", "subject", "email")}
        self.vault.data["account"] = kept
        self.vault.save()

    async def disconnect(self) -> bool:
        """Forget the tokens. Returns whether OpenAI confirmed the sign-out."""
        account = self.account
        done = False
        if account.get("refresh_token"):
            form = {
                "token": account["refresh_token"],
                "token_type_hint": "refresh_token",
                "client_id": account["client_id"],
            }
            try:
                done = (await self.http.post(REVOKE, data=form)).status_code == 200
            except httpx.HTTPError:
                done = False
        self._forget()
        return done

    async def _pick_model(self, token: str) -> str:
        if not self.model:
            response = await self.http.get(f"{API}/models", headers={"Authorization": f"Bearer {token}"})
            if response.status_code != 200:
                raise _explain(_error_code(response), response.status_code)
            names = [m["slug"] for m in response.json().get("models", []) if m.get("visibility") == "list"]
            if not names:
                raise ChatGPTError("Your ChatGPT plan didn't offer any models to this app.")
            self.model = next((m for m in PREFERRED_MODELS if m in names), names[0])
        return self.model

    async def ask(self, instructions: str, content: list[dict[str, str]], answer: type[T]) -> T:
        """Ask one question and get an answer in the given shape."""
        try:
            text = await self._request(instructions, content, answer)
        except httpx.HTTPError as error:
            raise _explain("") from error
        try:
            return answer.model_validate_json(text)
        except ValidationError as error:
            raise ChatGPTError("ChatGPT's answer was cut short. Try again.") from error

    async def _request(self, instructions: str, content: list[dict[str, str]], answer: type[BaseModel]) -> str:
        token = await self._token()
        body = {
            "model": await self._pick_model(token),
            "instructions": instructions,
            "input": [{"role": "user", "content": content}],
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": answer.__name__.lower(),
                    "strict": True,
                    "schema": answer.model_json_schema(),
                }
            },
            "store": False,
            "stream": True,
        }
        return await self._stream(token, body)

    async def _stream(self, token: str, body: dict[str, Any]) -> str:
        parts: list[str] = []
        headers = {"Authorization": f"Bearer {token}"}
        async with self.http.stream("POST", f"{API}/responses", json=body, headers=headers) as response:
            if response.status_code != 200:
                await response.aread()
                raise _explain(_error_code(response), response.status_code)
            async for line in response.aiter_lines():
                if not line.startswith("data:") or line.endswith("[DONE]"):
                    continue
                event = json.loads(line[5:])
                kind = event.get("type")
                if kind == "response.output_text.delta":
                    parts.append(event["delta"])
                elif kind == "response.completed":
                    return "".join(parts)
                elif kind in ("response.failed", "response.incomplete", "error"):
                    error = (event.get("response") or {}).get("error") or event.get("error") or {}
                    raise _explain(str(error.get("code") or kind))
        raise _explain("")
