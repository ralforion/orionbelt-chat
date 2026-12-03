# SPDX-FileCopyrightText: RALFORION d.o.o.
#
# SPDX-License-Identifier: BUSL-1.1

"""Sign-in through Chainlit's own OAuth routes, against the fake identity provider.

Drives `chainlit.server.app` over ASGI: the login redirect, the callback with
its state cookie, the session cookie Chainlit issues, and logout. These are
the routes a browser hits, so a mismatch between what the provider returns
and what Chainlit expects of it shows up here rather than in production.
"""

import json
from dataclasses import replace
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
from chainlit.auth import get_token_from_cookies
from chainlit.context import init_http_context

from orionbelt_chat import sign_in
from orionbelt_chat.oidc import DEFAULT_ROLE_CLAIMS, DEFAULT_USER_CLAIMS, OidcConfigError
from orionbelt_chat.settings import settings
from tests.fake_idp import CLIENT_ID, CLIENT_SECRET, ISSUER, FakeIdp, User

AUTH_SECRET = "test-chainlit-auth-secret-" + "x" * 40
CHAT = "http://chat.test"
ALICE = User(
    sub="u-alice", username="alice", roles=["analyst"], email="alice@example.com", name="Alice"
)
BOB = User(sub="u-bob", username="bob", roles=["viewer"])


@pytest.fixture()
def idp() -> FakeIdp:
    return FakeIdp()


@pytest.fixture()
def oidc_settings(monkeypatch):
    """Sign-in settings for the fake IdP, and Chainlit's globals put back afterwards."""
    import chainlit.oauth_providers as chainlit_oauth
    from chainlit.config import config as chainlit_config

    monkeypatch.setenv("CHAINLIT_AUTH_SECRET", AUTH_SECRET)
    monkeypatch.delenv("CHAINLIT_URL", raising=False)
    values = {
        "oidc_issuer": ISSUER,
        "oidc_client_id": CLIENT_ID,
        "oidc_client_secret": CLIENT_SECRET,
        "oidc_client_secret_file": "",
        "oidc_scopes": "openid profile email",
        "oidc_provider_name": "SSO",
        "oidc_allowed_roles": "",
        "oidc_role_claims": DEFAULT_ROLE_CLAIMS,
        "oidc_user_claims": DEFAULT_USER_CLAIMS,
        "oidc_client_auth": "client_secret_post",
    }
    for name, value in values.items():
        monkeypatch.setattr(settings, name, value)
    monkeypatch.setattr(chainlit_oauth, "providers", list(chainlit_oauth.providers))
    for hook in ("oauth_callback", "on_logout", "on_app_startup", "on_app_shutdown"):
        monkeypatch.setattr(chainlit_config.code, hook, None)
    monkeypatch.setattr(sign_in, "_state", None)
    # register() wraps Chainlit's authentication; put the original back after.
    import chainlit.auth as chainlit_auth

    monkeypatch.setattr(chainlit_auth, "authenticate_user", chainlit_auth.authenticate_user)
    return monkeypatch


@pytest.fixture()
async def chat(oidc_settings, idp):
    """An HTTP client for the Chainlit app with sign-in registered and discovery done."""
    from chainlit.server import app

    assert sign_in.register(transport=idp.transport())
    await sign_in._state.client.discovery()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url=CHAT, follow_redirects=False
    ) as client:
        yield client


async def _log_in(chat: httpx.AsyncClient, idp: FakeIdp, user: User) -> httpx.Response:
    """What a browser does: start the login, sign in at the IdP, come back."""
    start = await chat.get("/auth/oauth/SSO")
    assert start.status_code in (302, 307), start.text
    authorize = urlsplit(start.headers["location"])
    params = {k: v[0] for k, v in parse_qs(authorize.query).items()}
    code = idp.authorize(user, params["redirect_uri"])
    return await chat.get(
        "/auth/oauth/SSO/callback", params={"code": code, "state": params["state"]}
    )


def _session_user(chat: httpx.AsyncClient) -> dict:
    token = get_token_from_cookies(dict(chat.cookies))
    assert token, "no session cookie was set"
    return jwt.decode(token, AUTH_SECRET, algorithms=["HS256"])


class TestRegister:
    def test_off_without_an_issuer(self, oidc_settings):
        import chainlit.oauth_providers as chainlit_oauth

        oidc_settings.setattr(settings, "oidc_issuer", "")
        before = list(chainlit_oauth.providers)
        assert sign_in.register() is False
        assert chainlit_oauth.providers == before

    def test_bad_settings_refuse_to_start_and_register_nothing(self, oidc_settings):
        from chainlit.config import config as chainlit_config

        oidc_settings.setattr(settings, "oidc_client_id", "")
        with pytest.raises(OidcConfigError):
            sign_in.register()
        assert chainlit_config.code.oauth_callback is None
        assert sign_in._state is None


class TestLogin:
    async def test_the_login_page_offers_the_provider(self, chat):
        config = (await chat.get("/auth/config")).json()
        assert config["requireLogin"] is True
        assert config["oauthProviders"][0] == "SSO"

    async def test_the_redirect_asks_the_idp_for_a_code(self, chat, idp):
        start = await chat.get("/auth/oauth/SSO")
        location = urlsplit(start.headers["location"])
        assert f"{location.scheme}://{location.netloc}{location.path}" == (
            ISSUER + "/protocol/openid-connect/auth"
        )
        params = parse_qs(location.query)
        assert params["client_id"] == [CLIENT_ID]
        assert params["response_type"] == ["code"]
        assert params["scope"] == ["openid profile email"]
        assert params["redirect_uri"] == [CHAT + "/auth/oauth/SSO/callback"]
        assert "client_secret" not in params

    async def test_a_login_before_discovery_says_to_wait(self, oidc_settings, idp):
        from chainlit.server import app

        sign_in.register(transport=idp.transport())
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=CHAT
        ) as client:
            response = await client.get("/auth/oauth/SSO")
        assert response.status_code == 503

    async def test_a_signed_in_user_gets_a_session_with_only_a_handle(self, chat, idp):
        response = await _log_in(chat, idp, ALICE)
        assert response.status_code == 302
        assert response.headers["location"].endswith("/login/callback?success=True")

        user = _session_user(chat)
        assert user["identifier"] == "alice"
        assert user["display_name"] == "Alice"
        handle = user["metadata"][sign_in.SESSION_KEY]
        sign_in_record = sign_in._state.store.get(handle)
        assert sign_in_record is not None
        assert sign_in_record.roles == {"analyst"}

        # The cookie is signed, not encrypted: no token may be in it.
        tokens = sign_in_record.tokens
        cookie_payload = json.dumps(user)
        for secret in (tokens.access_token, tokens.refresh_token, tokens.id_token):
            assert secret and secret not in cookie_payload

    async def test_a_forged_state_is_refused(self, chat, idp):
        await chat.get("/auth/oauth/SSO")
        code = idp.authorize(ALICE, CHAT + "/auth/oauth/SSO/callback")
        response = await chat.get(
            "/auth/oauth/SSO/callback", params={"code": code, "state": "forged"}
        )
        assert "error=oauthSignin" in response.headers["location"]
        assert len(sign_in._state.store) == 0

    async def test_a_user_without_an_allowed_role_is_turned_away(self, chat, idp, oidc_settings):
        config = replace(sign_in._state.config, allowed_roles=frozenset({"analyst"}))
        oidc_settings.setattr(sign_in._state, "config", config)
        refused = await _log_in(chat, idp, BOB)
        assert "error=oauthSignin" in refused.headers["location"]
        assert len(sign_in._state.store) == 0
        assert len(idp.revoked) == 1  # the refused sign-in's tokens are revoked

        admitted = await _log_in(chat, idp, ALICE)
        assert admitted.headers["location"].endswith("success=True")

    async def test_logout_ends_the_sign_in_and_revokes_it(self, chat, idp):
        await _log_in(chat, idp, ALICE)
        handle = _session_user(chat)["metadata"][sign_in.SESSION_KEY]
        refresh = sign_in._state.store.get(handle).tokens.refresh_token

        response = await chat.post("/logout")
        assert response.status_code == 200
        assert sign_in._state.store.get(handle) is None
        assert idp.revoked == [refresh]


def _expire(handle: str) -> None:
    """Make the sign-in's access token due for renewal now."""
    record = sign_in._state.store.get(handle)
    record.tokens = replace(record.tokens, expires_at=0)


class TestCookieAfterSignInEnds:
    """A cookie copied before the sign-in ended is refused wherever Chainlit checks one."""

    async def test_a_cookie_replayed_after_logout_is_refused(self, chat, idp):
        await _log_in(chat, idp, ALICE)
        saved = dict(chat.cookies)
        assert (await chat.get("/user")).status_code == 200

        await chat.post("/logout")
        chat.cookies.clear()
        for name, value in saved.items():
            chat.cookies.set(name, value)

        response = await chat.get("/user")
        assert response.status_code == 401
        assert response.json()["detail"] == "Your sign-in has ended"

    async def test_the_websocket_check_refuses_it_too(self, chat, idp):
        import chainlit.auth as chainlit_auth
        from fastapi import HTTPException

        await _log_in(chat, idp, ALICE)
        token = get_token_from_cookies(dict(chat.cookies))
        assert await chainlit_auth.get_current_user(token=token)
        await chat.post("/logout")
        with pytest.raises(HTTPException) as refused:
            await chainlit_auth.get_current_user(token=token)
        assert refused.value.status_code == 401

    async def test_a_role_taken_away_at_the_idp_is_refused_at_renewal(
        self, chat, idp, oidc_settings
    ):
        config = replace(sign_in._state.config, allowed_roles=frozenset({"analyst"}))
        oidc_settings.setattr(sign_in._state, "config", config)
        oidc_settings.setattr(sign_in._state.client, "config", config)
        erin = User(sub="u-erin", username="erin", roles=["analyst"])
        await _log_in(chat, idp, erin)
        assert (await chat.get("/user")).status_code == 200

        erin.roles.clear()
        _expire(_session_user(chat)["metadata"][sign_in.SESSION_KEY])
        assert (await chat.get("/user")).status_code == 401

    async def test_an_unreachable_idp_answers_503_for_an_expired_session(self, chat, idp):
        await _log_in(chat, idp, ALICE)
        _expire(_session_user(chat)["metadata"][sign_in.SESSION_KEY])
        idp.token_status = 503
        assert (await chat.get("/user")).status_code == 503

    def test_chainlit_still_authenticates_where_the_wrapper_sits(self):
        """Pins the Chainlit internals the check relies on.

        Every protected route depends on `get_current_user`, and the websocket
        connect calls the same function. Should a Chainlit upgrade route
        either somewhere else, this fails instead of the check going quiet.
        """
        import inspect

        import chainlit.auth as chainlit_auth
        import chainlit.server as chainlit_server
        import chainlit.socket as chainlit_socket

        assert chainlit_socket.get_current_user is chainlit_auth.get_current_user
        assert chainlit_server.get_current_user is chainlit_auth.get_current_user
        assert "authenticate_user(token)" in inspect.getsource(chainlit_auth.get_current_user)


class TestCheckSignedIn:
    async def _session_from_login(self, chat, idp, user=ALICE):
        import chainlit as cl

        await _log_in(chat, idp, user)
        token = get_token_from_cookies(dict(chat.cookies))
        claims = _session_user(chat)
        init_http_context(
            user=cl.User(identifier=claims["identifier"], metadata=claims["metadata"]),
            auth_token=token,
        )
        return claims["metadata"][sign_in.SESSION_KEY]

    async def test_nothing_to_check_when_sign_in_is_off(self, oidc_settings):
        init_http_context(user=None)
        assert await sign_in.check_signed_in() is None

    async def test_a_live_sign_in_goes_on(self, chat, idp):
        await self._session_from_login(chat, idp)
        assert await sign_in.check_signed_in() is None

    async def test_a_sign_in_the_idp_ended_stops_the_session(self, chat, idp):
        _expire(await self._session_from_login(chat, idp))
        idp.refresh_error = "invalid_grant"  # the user was disabled or signed out at the IdP
        assert await sign_in.check_signed_in() == sign_in.SIGN_IN_ENDED

    async def test_a_session_from_before_a_restart_must_sign_in_again(self, chat, idp):
        handle = await self._session_from_login(chat, idp)
        await sign_in._state.store.remove(handle, revoke=False)
        assert await sign_in.check_signed_in() == sign_in.SIGN_IN_ENDED

    async def test_a_session_without_a_token_is_not_trusted(self, chat):
        import chainlit as cl

        user = cl.User(identifier="alice", metadata={sign_in.SESSION_KEY: "anything"})
        init_http_context(user=user)
        assert await sign_in.check_signed_in() == sign_in.SIGN_IN_ENDED

    async def test_an_unreachable_idp_holds_an_expired_session(self, chat, idp):
        _expire(await self._session_from_login(chat, idp))
        idp.token_status = 503
        assert await sign_in.check_signed_in() == sign_in.IDP_UNAVAILABLE


class TestDiscoveryAtStartup:
    async def test_retries_until_the_idp_answers(self, oidc_settings, idp):
        attempts = []

        def flaky(request):
            attempts.append(request)
            if len(attempts) < 3:
                raise httpx.ConnectError("not up yet", request=request)
            return idp.handle(request)

        oidc_settings.setattr(sign_in, "_DISCOVERY_RETRY_FIRST", 0.0)
        sign_in.register(transport=httpx.MockTransport(flaky))
        await sign_in._on_startup()
        await sign_in._state.discovery_task
        assert sign_in._state.client.discovered is not None
        assert len(attempts) == 3

    async def test_gives_up_on_a_document_that_contradicts_the_settings(
        self, oidc_settings, idp, caplog
    ):
        idp.discovery_overrides["issuer"] = "https://elsewhere.test"
        sign_in.register(transport=idp.transport())
        await sign_in._on_startup()
        await sign_in._state.discovery_task
        assert sign_in._state.client.discovered is None
        assert "cannot work" in caplog.text


# What the servers answer, as they word it (OrionBelt Semantic Layer MCP 3.2,
# OrionBelt Analytics 2.5).
OBSL_API_INTERACTION = (
    "The identity provider wants you to sign in again (MFA or conditional access) "
    "(403 DATA_SOURCE_SIGN_IN_INTERACTION_REQUIRED): AADSTS50076 — sign in again "
    "in your MCP client; retrying will not help"
)
OBSL_EXCHANGE_CONSENT = (
    "Your sign-in could not be exchanged for an OBSL token (the identity provider "
    "answered consent_required: AADSTS65001): consent is missing for this server's "
    "permission on OBSL: sign in again in your MCP client and consent, or ask an "
    "administrator to grant it."
)
OBA_TOOL_ERROR = (
    "[DATA_SOURCE_SIGN_IN_INTERACTION_REQUIRED] The identity provider wants the user "
    "at its sign-in page first"
)
CLAIMS = '{"access_token":{"capolids":{"essential":true,"values":["c1a"]}}}'


def _oba_connect_answer(code: str, claims: str | None = None) -> str:
    answer = {
        "success": False,
        "error": "Logging in to finance as you failed",
        "error_type": "data_source_sign_in",
        "suggestions": ["Sign in again in your MCP client"],
        "code": code,
    }
    if claims is not None:
        answer["claims"] = claims
    return json.dumps(answer)


class TestSignInAgainFrom:
    """Which tool results mean the IdP wants the user at its sign-in page."""

    @pytest.mark.parametrize(
        ("text", "prompt"),
        [
            (OBSL_API_INTERACTION, "login"),
            (OBSL_EXCHANGE_CONSENT, "consent"),
            (OBA_TOOL_ERROR, "login"),
        ],
    )
    def test_a_tool_error_saying_so(self, text, prompt):
        assert sign_in.sign_in_again_from(text, is_error=True) == sign_in.SignInAgain(prompt)

    def test_analytics_connect_answer_carries_entras_claims_challenge(self):
        text = _oba_connect_answer(sign_in.INTERACTION_REQUIRED, CLAIMS)
        again = sign_in.sign_in_again_from(text, is_error=False)
        assert again == sign_in.SignInAgain("login", CLAIMS)

    @pytest.mark.parametrize("claims", ["not json", '["a list"]', "{" + "x" * 5000 + "}"])
    def test_a_claims_challenge_that_is_no_json_object_is_dropped(self, claims):
        text = _oba_connect_answer(sign_in.INTERACTION_REQUIRED, claims)
        assert sign_in.sign_in_again_from(text, is_error=False) == sign_in.SignInAgain("login")

    @pytest.mark.parametrize(
        ("text", "is_error"),
        [
            # Other sign-in answers: the model passes on the server's advice.
            (_oba_connect_answer("DATA_SOURCE_SIGN_IN_REFUSED"), False),
            ("[DATA_SOURCE_SIGN_IN_UNAVAILABLE] try again shortly", True),
            ("[SIGN_IN_REQUIRED] connect with the identity provider's token", True),
            # A result that is no error may mention it as data.
            ('{"columns": ["login_required", "region"]}', False),
            ("users with interaction_required set: 3", False),
            # Only whole words.
            ("no_interaction_required_here", True),
        ],
    )
    def test_anything_else(self, text, is_error):
        assert sign_in.sign_in_again_from(text, is_error=is_error) is None


class TestSignInAgain:
    """The link signs the same browser's user in again through the IdP's page."""

    async def _session(self, chat, idp, user=ALICE) -> str:
        import chainlit as cl

        await _log_in(chat, idp, user)
        claims = _session_user(chat)
        init_http_context(
            user=cl.User(identifier=claims["identifier"], metadata=claims["metadata"]),
            auth_token=get_token_from_cookies(dict(chat.cookies)),
        )
        return claims["metadata"][sign_in.SESSION_KEY]

    @staticmethod
    def _link(message: str) -> str:
        return message.split("](", 1)[1].split(")", 1)[0]

    @staticmethod
    def _params(response: httpx.Response) -> dict[str, str]:
        assert response.status_code in (302, 307), response.text
        return {k: v[0] for k, v in parse_qs(urlsplit(response.headers["location"]).query).items()}

    async def test_the_link_asks_for_the_sign_in_page_and_ends_the_old_sign_in(self, chat, idp):
        handle = await self._session(chat, idp)
        refresh = sign_in._state.store.get(handle).tokens.refresh_token
        message = sign_in.sign_in_again_message("OrionBelt Analytics", sign_in.SignInAgain())
        assert message.startswith("**OrionBelt Analytics** needs you to sign in again")
        params = self._params(await chat.get(self._link(message)))
        assert params["prompt"] == "login"
        assert "claims" not in params
        # Everything else is Chainlit's own redirect.
        assert params["redirect_uri"] == CHAT + "/auth/oauth/SSO/callback"
        assert params["scope"] == "openid profile email"
        assert sign_in._state.store.get(handle) is None
        assert refresh in idp.revoked

    async def test_the_new_sign_in_completes_as_any_other(self, chat, idp):
        await self._session(chat, idp)
        message = sign_in.sign_in_again_message("S", sign_in.SignInAgain())
        params = self._params(await chat.get(self._link(message)))
        code = idp.authorize(ALICE, params["redirect_uri"])
        done = await chat.get(
            "/auth/oauth/SSO/callback", params={"code": code, "state": params["state"]}
        )
        assert done.status_code in (302, 307), done.text
        new_handle = _session_user(chat)["metadata"][sign_in.SESSION_KEY]
        assert sign_in._state.store.get(new_handle) is not None

    async def test_entras_claims_challenge_and_a_consent(self, chat, idp):
        await self._session(chat, idp)
        again = sign_in.SignInAgain("consent", CLAIMS)
        params = self._params(await chat.get(self._link(sign_in.sign_in_again_message("S", again))))
        assert (params["prompt"], params["claims"]) == ("consent", CLAIMS)

    async def test_a_link_works_once(self, chat, idp):
        await self._session(chat, idp)
        link = self._link(sign_in.sign_in_again_message("S", sign_in.SignInAgain()))
        assert self._params(await chat.get(link))["prompt"] == "login"
        # Same browser, same cookie, the new sign-in not yet done: used up all the same.
        assert "prompt" not in self._params(await chat.get(link))

    async def test_in_another_browser_it_is_an_ordinary_login(self, chat, idp):
        handle = await self._session(chat, idp)
        link = self._link(sign_in.sign_in_again_message("S", sign_in.SignInAgain()))
        chat.cookies.clear()
        assert "prompt" not in self._params(await chat.get(link))
        assert sign_in._state.store.get(handle) is not None

    async def test_another_users_session_cannot_use_it(self, chat, idp):
        alice = await self._session(chat, idp)
        link = self._link(sign_in.sign_in_again_message("S", sign_in.SignInAgain()))
        chat.cookies.clear()
        await _log_in(chat, idp, BOB)
        assert "prompt" not in self._params(await chat.get(link))
        assert sign_in._state.store.get(alice) is not None

    async def test_an_old_link_is_an_ordinary_login(self, chat, idp):
        handle = await self._session(chat, idp)
        link = self._link(sign_in.sign_in_again_message("S", sign_in.SignInAgain()))
        nonce = parse_qs(urlsplit(link).query)["again"][0]
        owner, again, since = sign_in._state.sign_in_again[nonce]
        sign_in._state.sign_in_again[nonce] = (owner, again, since - 601)
        assert "prompt" not in self._params(await chat.get(link))
        assert sign_in._state.store.get(handle) is not None

    async def test_no_link_without_a_sign_in(self, oidc_settings):
        init_http_context(user=None)
        assert sign_in.sign_in_again_message("S", sign_in.SignInAgain()) is None

    async def test_registering_again_replaces_the_route(self, chat, oidc_settings, idp):
        from chainlit.server import app

        oidc_settings.setattr(sign_in, "_state", None)
        assert sign_in.register(transport=idp.transport())
        names = [getattr(r, "name", None) for r in app.router.routes]
        assert names.count("orionbelt_chat_login") == 1
        assert names[0] == "orionbelt_chat_login"
