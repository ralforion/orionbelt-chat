# SPDX-FileCopyrightText: RALFORION d.o.o.
#
# SPDX-License-Identifier: BUSL-1.1

"""A fake OpenID Connect provider, served through `httpx.MockTransport`.

Shaped like Keycloak: realm roles in the access token's `realm_access.roles`,
`refresh_expires_in` in token responses, an encryption key published next to
the signing key, refresh tokens rotated on each use. It signs real RS256
tokens with a key generated per instance, so every check the client makes
(signature, issuer, audience, lifetime) runs for real.
"""

from __future__ import annotations

import base64
import json
import secrets
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, unquote_plus

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

ISSUER = "https://idp.test/realms/analytics"
CLIENT_ID = "orionbelt-chat"
CLIENT_SECRET = "chat-client-secret"


def new_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def public_jwk(key: rsa.RSAPrivateKey, kid: str, **extra: Any) -> dict[str, Any]:
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    return {**jwk, "kid": kid, "use": "sig", **extra}


@dataclass
class User:
    sub: str
    username: str
    roles: list[str] = field(default_factory=list)
    email: str | None = None
    name: str | None = None


@dataclass
class FakeIdp:
    issuer: str = ISSUER
    client_id: str = CLIENT_ID
    client_secret: str = CLIENT_SECRET
    access_lifetime: int = 300
    refresh_lifetime: int = 1800
    rotate_refresh: bool = True
    # When set, the refresh grant answers 400 with this OAuth error code.
    refresh_error: str | None = None
    # When set, the token endpoint answers with this HTTP status and no body.
    token_status: int | None = None
    # Override or remove (value None) keys of the discovery document.
    discovery_overrides: dict[str, Any] = field(default_factory=dict)
    # When set, the next refresh returns an ID token for this subject instead.
    refresh_id_token_sub: str | None = None
    # When false, a refresh response carries no new refresh token.
    refresh_returns_refresh_token: bool = True
    # When false, a refresh response carries no new ID token.
    refresh_returns_id_token: bool = True
    # How the client must authenticate, and only that way: Okta, for one,
    # registers a client for exactly one method.
    client_auth: str = "client_secret_post"
    # When set, the JWKS endpoint answers with this HTTP status: a key outage.
    jwks_status: int | None = None
    # Scopes a refresh may narrow to, and the audience each puts in the access
    # token: Keycloak's optional client scopes with an Audience mapper. A
    # refresh asking for any other scope is refused with `invalid_scope`.
    scope_audiences: dict[str, str] = field(default_factory=dict)
    # A refresh asking for one of these scopes is refused with this OAuth error.
    scope_errors: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.key = new_key()
        self.kid = "sig-1"
        self.extra_jwks: list[dict[str, Any]] = [
            # Keycloak publishes its RSA-OAEP key too; it must never verify a token.
            {**public_jwk(new_key(), "enc-1"), "use": "enc", "alg": "RSA-OAEP"}
        ]
        self.codes: dict[str, tuple[User, str]] = {}
        self.refresh_tokens: dict[str, User] = {}
        self.issued_refresh_tokens: list[str] = []
        self.revoked: list[str] = []
        self.requests: list[httpx.Request] = []

    # ── Test helpers ──

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def authorize(self, user: User, redirect_uri: str) -> str:
        """What the IdP's login page does: issue a code for `user`."""
        code = secrets.token_urlsafe(16)
        self.codes[code] = (user, redirect_uri)
        return code

    def sign(
        self,
        claims: dict[str, Any],
        *,
        key: rsa.RSAPrivateKey | None = None,
        kid: str | None = None,
        alg: str = "RS256",
    ) -> str:
        headers = {"kid": kid or self.kid}
        return jwt.encode(claims, key or self.key, algorithm=alg, headers=headers)

    def id_token_claims(self, user: User, **overrides: Any) -> dict[str, Any]:
        now = int(time.time())
        claims: dict[str, Any] = {
            "iss": self.issuer,
            "aud": self.client_id,
            "azp": self.client_id,
            "sub": user.sub,
            "iat": now,
            "exp": now + self.access_lifetime,
            "preferred_username": user.username,
            "typ": "ID",
        }
        if user.email:
            claims["email"] = user.email
            claims["email_verified"] = True
        if user.name:
            claims["name"] = user.name
        claims.update(overrides)
        return {k: v for k, v in claims.items() if v is not None}

    def access_token_claims(self, user: User, aud: str | list[str] = "account") -> dict[str, Any]:
        now = int(time.time())
        return {
            "iss": self.issuer,
            "aud": aud,
            "azp": self.client_id,
            "sub": user.sub,
            "iat": now,
            "exp": now + self.access_lifetime,
            "jti": secrets.token_hex(8),  # as Keycloak's: no two tokens are alike
            "typ": "Bearer",
            "realm_access": {"roles": list(user.roles)},
        }

    def token_requests(self, grant_type: str) -> list[dict[str, str]]:
        forms = [_form(r) for r in self.requests if r.url.path.endswith("/token")]
        return [f for f in forms if f.get("grant_type") == grant_type]

    def rotate_signing_key(self) -> None:
        """Sign from now on with a key the client has not seen, as after a key rollover."""
        self.key = new_key()
        self.kid = f"sig-{secrets.token_hex(4)}"

    def jwks_requests(self) -> int:
        return sum(1 for r in self.requests if r.url.path.endswith("/certs"))

    # ── The provider ──

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        base = httpx.URL(self.issuer).path
        if path == base + "/.well-known/openid-configuration":
            return httpx.Response(200, json=self.discovery_document())
        if path == base + "/protocol/openid-connect/certs":
            if self.jwks_status is not None:
                return httpx.Response(self.jwks_status)
            keys = [public_jwk(self.key, self.kid), *self.extra_jwks]
            return httpx.Response(200, json={"keys": keys})
        if path == base + "/protocol/openid-connect/token":
            return self._token(request, _form(request))
        if path == base + "/protocol/openid-connect/revoke":
            form = _form(request)
            if not self._client_authenticated(request, form):
                return httpx.Response(401, json={"error": "invalid_client"})
            self.revoked.append(form["token"])
            self.refresh_tokens.pop(form["token"], None)
            return httpx.Response(200)
        return httpx.Response(404)

    def discovery_document(self) -> dict[str, Any]:
        endpoint = self.issuer + "/protocol/openid-connect"
        doc: dict[str, Any] = {
            "issuer": self.issuer,
            "authorization_endpoint": endpoint + "/auth",
            "token_endpoint": endpoint + "/token",
            "jwks_uri": endpoint + "/certs",
            "revocation_endpoint": endpoint + "/revoke",
            "id_token_signing_alg_values_supported": ["PS384", "RS256", "HS256", "none"],
        }
        for key, value in self.discovery_overrides.items():
            if value is None:
                doc.pop(key, None)
            else:
                doc[key] = value
        return doc

    def _tokens_for(
        self, user: User, *, id_token_sub: str | None = None, scope: str | None = None
    ) -> dict[str, Any]:
        audiences = [
            self.scope_audiences[s] for s in (scope or "").split() if s in self.scope_audiences
        ]
        aud: str | list[str] = audiences or "account"
        body: dict[str, Any] = {
            "access_token": self.sign(self.access_token_claims(user, aud)),
            "token_type": "Bearer",
            "expires_in": self.access_lifetime,
            "refresh_expires_in": self.refresh_lifetime,
            "id_token": self.sign(self.id_token_claims(user, sub=id_token_sub or user.sub)),
        }
        refresh = secrets.token_urlsafe(24)
        self.refresh_tokens[refresh] = user
        self.issued_refresh_tokens.append(refresh)
        body["refresh_token"] = refresh
        return body

    def _client_authenticated(self, request: httpx.Request, form: dict[str, str]) -> bool:
        if self.client_auth == "client_secret_basic":
            header = request.headers.get("authorization", "")
            if not header.startswith("Basic ") or "client_secret" in form:
                return False
            # RFC 6749 §2.3.1: each half is form-urlencoded before encoding.
            user, _, password = base64.b64decode(header[6:]).decode().partition(":")
            return (unquote_plus(user), unquote_plus(password)) == (
                self.client_id,
                self.client_secret,
            )
        return (
            "authorization" not in request.headers
            and form.get("client_id") == self.client_id
            and form.get("client_secret") == self.client_secret
        )

    def _token(self, request: httpx.Request, form: dict[str, str]) -> httpx.Response:
        if self.token_status is not None:
            return httpx.Response(self.token_status)
        if not self._client_authenticated(request, form):
            return httpx.Response(401, json={"error": "invalid_client"})
        grant = form.get("grant_type")
        if grant == "authorization_code":
            issued = self.codes.pop(form.get("code", ""), None)
            if issued is None or issued[1] != form.get("redirect_uri"):
                return httpx.Response(400, json={"error": "invalid_grant"})
            return httpx.Response(200, json=self._tokens_for(issued[0]))
        if grant == "refresh_token":
            if self.refresh_error:
                return httpx.Response(
                    400, json={"error": self.refresh_error, "error_description": "refused"}
                )
            token = form.get("refresh_token", "")
            user = self.refresh_tokens.get(token)
            if user is None:
                return httpx.Response(400, json={"error": "invalid_grant"})
            scope = form.get("scope")
            for requested in (scope or "").split():
                if requested in self.scope_errors:
                    error = self.scope_errors[requested]
                    return httpx.Response(
                        400, json={"error": error, "error_description": f"{requested} refused"}
                    )
                if requested not in self.scope_audiences and requested not in _OIDC_SCOPES:
                    return httpx.Response(
                        400,
                        json={
                            "error": "invalid_scope",
                            "error_description": f"Invalid scopes: {requested}",
                        },
                    )
            if self.rotate_refresh:
                del self.refresh_tokens[token]
            body = self._tokens_for(user, id_token_sub=self.refresh_id_token_sub, scope=scope)
            if not self.refresh_returns_refresh_token:
                self.refresh_tokens.pop(body.pop("refresh_token"))
                body.pop("refresh_expires_in")
            if not self.refresh_returns_id_token:
                body.pop("id_token")
            return httpx.Response(200, json=body)
        return httpx.Response(400, json={"error": "unsupported_grant_type"})


_OIDC_SCOPES = frozenset({"openid", "profile", "email", "offline_access"})


def _form(request: httpx.Request) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
