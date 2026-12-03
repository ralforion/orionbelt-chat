# SPDX-FileCopyrightText: RALFORION d.o.o.
#
# SPDX-License-Identifier: BUSL-1.1

"""Signing users in to the chat with OpenID Connect: Chainlit's half.

`register()` adds one OIDC provider to Chainlit's login page when OIDC_ISSUER
is set, and does nothing otherwise. Chainlit's own providers are not used:
the generic one drops the refresh token, the Keycloak one keeps it on an
object every login shares, so two concurrent logins can swap tokens, and the
Azure one puts it in the session cookie. Here the tokens stay in this process
(`oidc.TokenStore`) and the cookie carries only a handle to them.

The session cookie outlives the sign-in by design: Chainlit issues it for
`user_session_timeout` (15 days), while the IdP may end a sign-in within
minutes, and a cookie copied before a sign-out stays valid to Chainlit. Two
checks close that gap, both asking the store for a current access token, which
renews it when due:

- Chainlit's own authentication (`chainlit.auth.authenticate_user`) is
  wrapped, so every protected HTTP route and every websocket connection is
  refused once the sign-in behind the cookie has ended.
- `check_signed_in()` runs at every new chat and every message, for a
  websocket that stays open while the sign-in ends.

A server acting as the user can need more than the sign-in has: multi-factor
authentication, an access policy, a consent, which only the IdP's sign-in page
can satisfy. `sign_in_again_from()` recognises a tool result saying so, and
`sign_in_again_message()` gives the user a link that signs them in again
through that page (`prompt=login`, with the claims challenge Entra ID sent).
"""

from __future__ import annotations

import asyncio
import functools
import json
import logging
import re
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import chainlit as cl
import chainlit.auth as chainlit_auth
import chainlit.oauth_providers as chainlit_oauth
import httpx
from chainlit.auth import get_token_from_cookies
from chainlit.auth.jwt import decode_jwt
from chainlit.config import config as chainlit_config
from chainlit.context import context
from chainlit.oauth_providers import OAuthProvider
from fastapi import Depends, HTTPException, Request, Response
from fastapi.routing import APIRoute

from .oidc import (
    IdpUnavailableError,
    OidcClient,
    OidcConfig,
    OidcError,
    ScopeRefusedError,
    SignInBearerAuth,
    SignInEndedError,
    TokenStore,
    is_admitted,
    load_config,
    user_identifier,
)
from .settings import settings

logger = logging.getLogger(__name__)

#: The user metadata key holding the handle to a sign-in's tokens.
SESSION_KEY = "oidc_session"

SIGN_IN_ENDED = (
    "Your sign-in has ended. Sign out from the menu at the top right, then sign in again."
)
IDP_UNAVAILABLE = (
    "The sign-in service cannot be reached, so this session cannot be confirmed. "
    "Try again in a moment."
)
SCOPE_REFUSED = (
    "The sign-in service would not issue a token for scope `{scope}`, so the server "
    "that needs it cannot be reached as you ({reason}). Ask an administrator to check "
    "that server's scope and your access to it."
)

SIGN_IN_AGAIN = (
    "**{server}** needs you to sign in again: the sign-in service asks for it "
    "(multi-factor authentication, an access policy or a consent), so retrying "
    "will not help. [Sign in again]({link}), then start a new chat."
)

#: What OrionBelt Semantic Layer and Analytics answer when the identity
#: provider wants the user at its sign-in page before a data source lets them in.
INTERACTION_REQUIRED = "DATA_SOURCE_SIGN_IN_INTERACTION_REQUIRED"
# In a tool's error: that code, or the IdP's own OAuth error (OIDC Core
# §3.1.2.6), which a server that exchanges the user's token passes on.
_ASKS_FOR_SIGN_IN = re.compile(
    rf"\b({INTERACTION_REQUIRED}|interaction_required|login_required|consent_required)\b"
)
# A link to sign in again is good for this long, and once.
_SIGN_IN_AGAIN_TTL_SECONDS = 600
# Entra's claims challenge is a small JSON object; anything larger is not one.
_CLAIMS_MAX_CHARS = 4096
_LOGIN_ROUTE_NAME = "orionbelt_chat_login"

# A code exchanged but not yet turned into a user is forgotten after this long:
# Chainlit asks for the user right after the exchange, in the same request.
_PENDING_TTL_SECONDS = 300
# Backoff for reaching the IdP at startup, which may come up after the chat.
_DISCOVERY_RETRY_FIRST = 2.0
_DISCOVERY_RETRY_MAX = 60.0


class OidcProvider(OAuthProvider):
    """A Chainlit OAuth provider for any OpenID Connect identity provider."""

    def __init__(self, config: OidcConfig, client: OidcClient, store: TokenStore) -> None:
        self.id = config.provider_name
        self.env = []
        self.client_id = config.client_id
        self.authorize_params = {"scope": config.scopes, "response_type": "code"}
        self._config = config
        self._client = client
        self._store = store
        # access token -> (when, handle, ID token claims), between Chainlit's
        # `get_token` and `get_user_info`. Keyed by the token, so two logins in
        # flight at once cannot pick up each other's user.
        self._pending: dict[str, tuple[float, str, dict[str, Any]]] = {}

    def is_configured(self) -> bool:
        # Only ever registered with a validated configuration.
        return True

    # Chainlit reads this to build the redirect to the IdP. It comes from the
    # discovery document, which is fetched at startup; until it has been, a
    # login says so rather than sending the user to a guessed URL.
    @property
    def authorize_url(self) -> str:  # type: ignore[override]
        discovery = self._client.discovered
        if discovery is None:
            raise HTTPException(
                status_code=503,
                detail="The sign-in service has not been reached yet. Try again in a moment.",
            )
        return discovery.authorization_endpoint

    async def get_token(self, code: str, url: str) -> str:
        tokens = await self._client.exchange_code(code, url)
        if tokens.id_token is None:
            raise OidcError("The identity provider returned no ID token")
        id_claims = await self._client.verify_id_token(tokens.id_token)
        roles = await self._client.roles(id_claims, tokens.access_token)
        handle = self._store.add(tokens, id_claims=id_claims, roles=roles)
        now = asyncio.get_running_loop().time()
        for token, (since, *_rest) in list(self._pending.items()):
            if now - since > _PENDING_TTL_SECONDS:
                del self._pending[token]
        self._pending[tokens.access_token] = (now, handle, id_claims)
        return tokens.access_token

    async def get_user_info(self, token: str) -> tuple[dict[str, Any], cl.User]:
        pending = self._pending.pop(token, None)
        if pending is None:
            raise OidcError("No sign-in is waiting for this token")
        _since, handle, claims = pending
        name = claims.get("name")
        user = cl.User(
            identifier=user_identifier(claims, self._config.user_claims),
            display_name=name if isinstance(name, str) and name.strip() else None,
            metadata={"provider": self.id, SESSION_KEY: handle},
        )
        return claims, user


class _State:
    """What `register()` set up, for the callbacks and `check_signed_in()`."""

    def __init__(self, config: OidcConfig, client: OidcClient, store: TokenStore) -> None:
        self.config = config
        self.client = client
        self.store = store
        self.provider = OidcProvider(config, client, store)
        self.discovery_task: asyncio.Task[None] | None = None
        # One-time links to sign in again: nonce -> (sign-in handle, how, when).
        self.sign_in_again: dict[str, tuple[str, SignInAgain, float]] = {}


_state: _State | None = None


def register(*, transport: httpx.AsyncBaseTransport | None = None) -> bool:
    """Turn sign-in on when OIDC_ISSUER is set. Returns whether it is on.

    Raises `OidcConfigError` for settings that cannot work, so the app refuses
    to start instead of showing a login page nobody can get past. Chainlit
    then refuses to start without CHAINLIT_AUTH_SECRET.

    `transport` carries the requests to the identity provider; tests pass a
    fake one.
    """
    global _state  # noqa: PLW0603
    if _state is not None:
        return True
    config = load_config(settings)
    if config is None:
        return False
    client = OidcClient(config, transport=transport)
    store = TokenStore(client, max_age_seconds=chainlit_config.project.user_session_timeout)
    state = _State(config, client, store)
    # First, so that Chainlit's lookup by id finds this provider; and before
    # the decorator below, which refuses to register without a provider.
    chainlit_oauth.providers.insert(0, state.provider)
    _state = state
    _check_chainlit_authentication()
    cl.oauth_callback(_admit)
    cl.on_logout(_on_logout)
    cl.on_app_startup(_on_startup)
    cl.on_app_shutdown(_on_shutdown)
    _route_login()
    logger.info(
        "Sign-in: OpenID Connect via %s as client %s (%s)",
        config.issuer,
        config.client_id,
        f"roles {', '.join(sorted(config.allowed_roles))}"
        if config.allowed_roles
        else "every user the IdP signs in",
    )
    return True


async def _admit(
    provider_id: str,
    token: str,
    raw_user_data: dict[str, Any],
    default_user: cl.User,
    id_token: str | None = None,
) -> cl.User | None:
    """Chainlit's OAuth callback: admit the user, or refuse the login."""
    state = _state
    if state is None or provider_id != state.provider.id:
        # Another provider configured through Chainlit's OAUTH_* variables.
        logger.warning("Sign-in refused: provider %r is not the configured one", provider_id)
        return None
    handle = default_user.metadata.get(SESSION_KEY)
    sign_in = state.store.get(handle)
    if sign_in is None:
        return None
    if not is_admitted(sign_in.roles, state.config.allowed_roles):
        logger.warning(
            "Sign-in refused for %s: none of the allowed roles (%s)",
            default_user.identifier,
            ", ".join(sorted(state.config.allowed_roles)),
        )
        await state.store.remove(handle)
        return None
    logger.info("Signed in: %s", default_user.identifier)
    return default_user


def _handle_from_token(token: str | None) -> str | None:
    """The sign-in handle in a Chainlit session token, if it is valid and holds one.

    Read from the token rather than from the user Chainlit hands on: with a
    data layer that user comes from the database, and the token is the
    credential actually presented.
    """
    if not token:
        return None
    try:
        user = decode_jwt(token)
    except Exception:  # expired, forged or malformed: no sign-in behind it
        return None
    metadata = user.metadata if isinstance(user.metadata, dict) else {}
    handle = metadata.get(SESSION_KEY)
    return handle if isinstance(handle, str) else None


async def _confirm(token: str | None) -> None:
    """Return when the sign-in behind `token` is live, renewing it if due.

    Raises `SignInEndedError` when it has ended (signed out, refused by the
    IdP, a role taken away, or not known here) and another `OidcError` when
    the IdP is needed and cannot be reached.
    """
    state = _state
    if state is not None:
        await state.store.access_token(_handle_from_token(token))


def _check_chainlit_authentication() -> None:
    """Make Chainlit's own authentication refuse a cookie whose sign-in has ended.

    Every protected HTTP route depends on `get_current_user`, and the
    websocket's connect calls it; both reach `authenticate_user` through the
    `chainlit.auth` module, so wrapping it there covers all of them.
    """
    verify_cookie = chainlit_auth.authenticate_user

    # The same signature as Chainlit's, default included, so the wrapper is
    # also a valid FastAPI dependency should a route ever depend on it directly.
    async def authenticate_user(token: str = Depends(chainlit_auth.reuseable_oauth)) -> Any:
        user = await verify_cookie(token)
        try:
            await _confirm(token)
        except SignInEndedError as e:
            logger.info("Refused a session whose sign-in has ended: %s", e)
            raise HTTPException(status_code=401, detail="Your sign-in has ended") from e
        except OidcError as e:
            logger.warning("Could not confirm a sign-in: %s", e)
            raise HTTPException(
                status_code=503, detail="The sign-in service cannot be reached"
            ) from e
        return user

    chainlit_auth.authenticate_user = authenticate_user


async def _on_logout(request: Request, response: Response) -> dict[str, bool]:
    """End the sign-in behind the cookie being cleared, and revoke its tokens.

    The cookie is only cleared in this browser; a copy kept elsewhere is
    refused from now on, because the sign-in it names no longer exists.
    """
    state = _state
    if state is not None:
        token = get_token_from_cookies(dict(request.cookies))
        await state.store.remove(_handle_from_token(token))
    return {"success": True}


async def _on_startup() -> None:
    state = _state
    if state is not None:
        state.discovery_task = asyncio.create_task(_discover(state.client))


async def _on_shutdown() -> None:
    state = _state
    if state is not None and state.discovery_task is not None:
        state.discovery_task.cancel()


async def _discover(client: OidcClient) -> None:
    """Fetch the discovery document, retrying until the IdP answers."""
    delay = _DISCOVERY_RETRY_FIRST
    while True:
        try:
            await client.discovery()
            return
        except IdpUnavailableError as e:
            logger.warning(
                "Sign-in: the identity provider cannot be reached yet (%s); retrying in %.0fs",
                e,
                delay,
            )
        except OidcError as e:
            # The document contradicts the settings; retrying will not help.
            logger.error("Sign-in cannot work: %s", e)
            return
        await asyncio.sleep(delay)
        delay = min(delay * 2, _DISCOVERY_RETRY_MAX)


def _session_token() -> str | None:
    token = getattr(context.session, "token", None)
    return token if isinstance(token, str) else None


async def check_signed_in() -> str | None:
    """None when this chat session may go on; otherwise what to tell the user.

    The websocket was checked when it connected; this catches a sign-in that
    ends while it stays open. Fails closed: when the IdP cannot be reached to
    renew an expired token, the session waits rather than going on unconfirmed.
    """
    if _state is None:
        return None
    try:
        await _confirm(_session_token())
    except SignInEndedError as e:
        logger.info("Sign-in ended: %s", e)
        return SIGN_IN_ENDED
    except OidcError as e:
        logger.warning("Sign-in could not be confirmed: %s", e)
        return IDP_UNAVAILABLE
    return None


def session_auth() -> Callable[[str | None], httpx.Auth] | None:
    """Bearer auth with this chat session's sign-in, for MCP servers in `auth: user`.

    None while sign-in is off. Called with a server's scope, or None for the
    sign-in's own token. Each request asks for a current access token, so the
    servers see the token renewed as the session goes on, and requests stop
    once the sign-in ends.
    """
    if _state is None:
        return None
    return functools.partial(SignInBearerAuth, _state.store, _handle_from_token(_session_token()))


def problem_from(exc: BaseException) -> str | None:
    """What to tell the user when `exc` comes from this session's sign-in, else None.

    A request to an `auth: user` server fails with the sign-in's own error,
    wrapped on its way out of the MCP client (exception groups, causes). Told
    apart here so the chat asks the user to sign in again rather than trying
    to reconnect a server that would only refuse again.
    """
    found: list[OidcError] = []
    seen: set[int] = set()
    pending: list[BaseException] = [exc]
    while pending:
        current = pending.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        if isinstance(current, OidcError):
            found.append(current)
        if isinstance(current, BaseExceptionGroup):
            pending.extend(current.exceptions)
        pending.extend(e for e in (current.__cause__, current.__context__) if e is not None)
    if any(isinstance(e, SignInEndedError) for e in found):
        return SIGN_IN_ENDED
    refused = next((e for e in found if isinstance(e, ScopeRefusedError)), None)
    if refused is not None:
        return SCOPE_REFUSED.format(scope=refused.scope, reason=refused.reason)
    return IDP_UNAVAILABLE if found else None


# ── Signing in again ──────────────────────────────────────────────────────


@dataclass(frozen=True)
class SignInAgain:
    """How the next sign-in has to go: the OIDC `prompt`, and Entra ID's claims challenge."""

    prompt: str = "login"
    claims: str | None = None


def sign_in_again_from(text: str, *, is_error: bool) -> SignInAgain | None:
    """Whether a tool result says the user has to sign in again at the IdP's page, and how.

    OrionBelt Analytics' `connect_database` answers with a sign-in error object,
    which can carry Entra's claims challenge; its other tools, and the Semantic
    Layer MCP server, fail with the code in the error's text. A result that is
    not an error counts only as that object: a query result may well mention
    `login_required`.
    """
    answer = _json_object(text)
    if answer is not None and answer.get("error_type") == "data_source_sign_in":
        if answer.get("code") != INTERACTION_REQUIRED:
            return None
        return SignInAgain(claims=_claims_challenge(answer.get("claims")))
    if not is_error:
        return None
    match = _ASKS_FOR_SIGN_IN.search(text)
    if match is None:
        return None
    return SignInAgain(prompt="consent" if match.group(1) == "consent_required" else "login")


def _json_object(text: str) -> dict[str, Any] | None:
    if not text.lstrip().startswith("{"):
        return None
    try:
        value = json.loads(text)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _claims_challenge(value: Any) -> str | None:
    """Entra ID's claims challenge, a JSON object as a string, or None for anything else."""
    if not isinstance(value, str) or len(value) > _CLAIMS_MAX_CHARS:
        return None
    return value if _json_object(value) is not None else None


def sign_in_again_message(server: str, again: SignInAgain) -> str | None:
    """What to tell the user, with a link that signs this session's user in again.

    None while sign-in is off, or when this session has no sign-in to replace.
    The link works once, for a while, and only in the browser holding this
    session's cookie.
    """
    state = _state
    handle = _handle_from_token(_session_token()) if state is not None else None
    if state is None or handle is None:
        return None
    now = time.time()
    for nonce, (_, _, since) in list(state.sign_in_again.items()):
        if now - since > _SIGN_IN_AGAIN_TTL_SECONDS:
            del state.sign_in_again[nonce]
    nonce = secrets.token_urlsafe(24)
    state.sign_in_again[nonce] = (handle, again, now)
    link = f"{chainlit_config.run.root_path}/auth/oauth/{state.provider.id}?again={nonce}"
    return SIGN_IN_AGAIN.format(server=server, link=link)


def _route_login() -> None:
    """Put a route of ours before Chainlit's login redirect, `/auth/oauth/{provider_id}`.

    It hands every request to Chainlit's own handler, so the state cookie and
    the redirect URI are Chainlit's. Only for a link from
    `sign_in_again_message()` does it then add the OIDC `prompt` (and Entra's
    `claims`) to the redirect: Chainlit's provider parameters are the same
    for every login and cannot carry them. Replaced, not added again, when
    sign-in is registered anew.
    """
    from chainlit.server import app

    path = f"{chainlit_config.run.root_path}/auth/oauth/{{provider_id}}"
    routes = app.router.routes
    routes[:] = [r for r in routes if getattr(r, "name", None) != _LOGIN_ROUTE_NAME]
    routes.insert(0, APIRoute(path, _login, methods=["GET"], name=_LOGIN_ROUTE_NAME))


async def _login(provider_id: str, request: Request) -> Response:
    from chainlit.server import oauth_login

    again = await _take_sign_in_again(provider_id, request)
    response: Response = await oauth_login(provider_id, request)
    location = response.headers.get("location")
    if again is None or location is None:
        return response
    extra = {"prompt": again.prompt}
    if again.claims is not None:
        extra["claims"] = again.claims
    parts = urlsplit(location)
    query = [(k, v) for k, v in parse_qsl(parts.query) if k not in extra]
    response.headers["location"] = urlunsplit(
        parts._replace(query=urlencode([*query, *extra.items()]))
    )
    return response


async def _take_sign_in_again(provider_id: str, request: Request) -> SignInAgain | None:
    """The link's request to sign in again, if it is this browser's; its old sign-in ends.

    A link opened in another browser, a second time or too late leads to an
    ordinary sign-in: it can neither end someone else's sign-in nor be replayed.
    """
    state = _state
    nonce = request.query_params.get("again")
    if state is None or nonce is None or provider_id != state.provider.id:
        return None
    taken = state.sign_in_again.pop(nonce, None)
    if taken is None:
        return None
    handle, again, since = taken
    if time.time() - since > _SIGN_IN_AGAIN_TTL_SECONDS:
        return None
    if _handle_from_token(get_token_from_cookies(dict(request.cookies))) != handle:
        return None
    # The user is about to sign in anew; the old sign-in is not coming back.
    await state.store.remove(handle)
    return again
