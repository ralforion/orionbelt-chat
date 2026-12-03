# SPDX-FileCopyrightText: RALFORION d.o.o.
#
# SPDX-License-Identifier: BUSL-1.1

"""Declarative MCP server configuration.

The app shipped with exactly two servers welded into the source, so pointing it
at a third — someone else's MCP server, or your own — meant editing Python. This
module reads a YAML file instead, and keeps the two environment variables
working so existing deployments do not have to change anything.

The file looks like::

    servers:
      # A remote server over Streamable HTTP.
      - name: Weather
        endpoint: https://weather.example.com/mcp
        headers:
          Authorization: Bearer ${WEATHER_API_KEY}

      # A local Python module, launched the way the OrionBelt servers are.
      - name: My Analytics
        endpoint: ../my-analytics
        module: my_analytics

      # Anything else, launched however you like over stdio.
      - name: Filesystem
        command: npx
        args: ["-y", "@modelcontextprotocol/server-filesystem", "/data"]
        env:
          LOG_LEVEL: debug
        sampling: false       # may it call back for LLM sampling? (default false)
        skills: true          # offer its `skill://` skills? (default true)
        instructions: true    # pass its instructions to the model? (default true)

      # A remote server that acts as the signed-in user (needs OIDC sign-in).
      - name: OrionBelt Semantic Layer
        endpoint: https://obsl-mcp.example.com/mcp
        auth: user            # send each request with the user's access token
        scope: api://obsl-mcp/mcp.access  # optional: a token for this server alone

``${VAR}`` in an ``endpoint``, ``headers``, ``command``, ``args`` or ``env``
value is replaced by that environment variable (or the matching line in
``.env``), so an API key can be named here without being stored here.

Servers from the file are *added* to whatever the ``ANALYTICS_SERVER_DIR`` and
``SEMANTIC_LAYER_SERVER_DIR`` variables define, so the common case — "I want one
more server" — is a file with one entry. A file entry that reuses a built-in
name replaces it, which is how you repoint one; to switch a built-in off,
unset its environment variable.
"""

from __future__ import annotations

import functools
import logging
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from dotenv import dotenv_values

from .settings import settings

logger = logging.getLogger(__name__)

#: Looked for, in order, when MCP_SERVERS_FILE is not set.
DEFAULT_FILENAME = "mcp_servers.yaml"


class McpConfigError(Exception):
    """Raised for a malformed server configuration."""


#: `auth: user`: the server gets the signed-in user's access token as the
#: bearer token of every request (see sign_in.py), so it acts as that user.
USER_AUTH = "user"

# RFC 6749 §3.3: a scope is space-separated tokens of printable ASCII other
# than `"` and `\`.
_SCOPE_TOKEN = re.compile(r"[\x21\x23-\x5B\x5D-\x7E]+")


# Callers ask for servers, sampling flags and errors separately, so the config
# is read several times per session. The file is small enough that re-reading it
# keeps edits live without a restart; only the logging needs to be quietened.
_logged: set[tuple[int, str]] = set()


def _log_once(level: int, message: str) -> None:
    key = (level, message)
    if key not in _logged:
        _logged.add(key)
        logger.log(level, message)


@dataclass(frozen=True)
class ServerDef:
    """One configured MCP server, transport-agnostic."""

    name: str
    endpoint: str = ""
    module: str = ""
    command: str = ""
    args: tuple[str, ...] = ()
    headers: dict[str, str] = field(default_factory=dict)
    env: dict[str, str] = field(default_factory=dict)
    sampling: bool = False
    #: Offer the agent the skills this server publishes as `skill://` resources.
    skills: bool = True
    #: Pass the instructions this server sends at initialization on to the model.
    instructions: bool = True
    #: `USER_AUTH` to send the signed-in user's access token, or empty.
    auth: str = ""
    #: With `auth: user`, the scope of a token for this server alone, asked for
    #: with the sign-in's refresh token; empty sends the sign-in's own token.
    scope: str = ""

    @property
    def is_url(self) -> bool:
        return self.endpoint.startswith("http://") or self.endpoint.startswith("https://")


@dataclass(frozen=True)
class _Builtin:
    name: str
    module: str
    sampling: bool
    #: The settings holding its endpoint, auth mode and scope.
    endpoint_attr: str
    auth_attr: str
    scope_attr: str


# The two servers this app was built for. Kept as data rather than as branches
# so they travel the same code path as anything a user adds.
BUILTIN_DEFS: tuple[_Builtin, ...] = (
    _Builtin(
        name="OrionBelt Analytics",
        module="orionbelt_analytics",
        sampling=True,
        endpoint_attr="analytics_server_dir",
        auth_attr="analytics_server_auth",
        scope_attr="analytics_server_scope",
    ),
    _Builtin(
        name="OrionBelt Semantic Layer",
        module="orionbelt_semantic_layer",
        sampling=False,
        endpoint_attr="semantic_layer_server_dir",
        auth_attr="semantic_layer_server_auth",
        scope_attr="semantic_layer_server_scope",
    ),
)


def _builtin_defs() -> tuple[list[ServerDef], list[str]]:
    """Server definitions from the long-standing environment variables, and their errors."""
    defs: list[ServerDef] = []
    errors: list[str] = []
    for builtin in BUILTIN_DEFS:
        name = builtin.name
        endpoint = getattr(settings, builtin.endpoint_attr, "") or ""
        if not endpoint:
            continue
        where = builtin.auth_attr.upper()
        scope_where = builtin.scope_attr.upper()
        try:
            defn = ServerDef(
                name=name,
                endpoint=endpoint,
                module=builtin.module,
                sampling=builtin.sampling,
                auth=_parse_auth(getattr(settings, builtin.auth_attr, "") or None, where, name),
                scope=_parse_scope(
                    getattr(settings, builtin.scope_attr, "") or None, scope_where, name
                ),
            )
            _check_auth(defn, where, scope_where)
        except McpConfigError as exc:
            _log_once(logging.ERROR, f"MCP server '{name}' not started — {exc}")
            errors.append(str(exc))
            continue
        defs.append(defn)
    return defs, errors


def _parse_auth(raw: Any, where: str, name: str) -> str:
    if raw is None or raw == "":
        return ""
    if isinstance(raw, str) and raw.strip().lower() == USER_AUTH:
        return USER_AUTH
    raise McpConfigError(f"{where} ({name}): 'auth' can only be '{USER_AUTH}', got {raw!r}")


def _parse_scope(raw: Any, where: str, name: str) -> str:
    if raw is None or raw == "":
        return ""
    tokens = raw.split() if isinstance(raw, str) else []
    if not tokens or not all(_SCOPE_TOKEN.fullmatch(token) for token in tokens):
        raise McpConfigError(
            f"{where} ({name}): 'scope' must be OAuth scopes separated by spaces, got {raw!r}"
        )
    return " ".join(tokens)


def _check_auth(defn: ServerDef, where: str, scope_where: str | None = None) -> None:
    """Refuse an `auth: user` server that could not carry, or would clash with, the user's token."""
    if defn.auth != USER_AUTH:
        if defn.scope:
            raise McpConfigError(
                f"{scope_where or where} ({defn.name}): 'scope' names the token to send "
                f"as the user; it needs 'auth: {USER_AUTH}'"
            )
        return
    if not defn.is_url:
        raise McpConfigError(
            f"{where} ({defn.name}): 'auth: {USER_AUTH}' needs an HTTP endpoint; "
            "a subprocess server has no request to carry the user's token"
        )
    if any(key.lower() == "authorization" for key in defn.headers):
        raise McpConfigError(
            f"{where} ({defn.name}): 'auth: {USER_AUTH}' sends the user's token as the "
            "Authorization header; remove the 'Authorization' header"
        )
    if not settings.oidc_issuer.strip():
        # Without sign-in there is no user, and no token to send.
        raise McpConfigError(
            f"{where} ({defn.name}): 'auth: {USER_AUTH}' needs sign-in to be on (OIDC_ISSUER)"
        )


def app_root() -> Path:
    """Mirror the app root the CLI seeds, so a config — or skills — can live beside it."""
    for var in ("CHAINLIT_APP_ROOT", "ORIONBELT_CHAT_HOME"):
        value = os.environ.get(var, "").strip()
        if value:
            return Path(value).expanduser()
    return Path.home() / ".orionbelt-chat"


def config_path() -> Path | None:
    """Return the servers file to read, or None if there isn't one.

    An explicitly configured path is returned even when it does not exist, so a
    typo surfaces as an error rather than as silence.
    """
    configured = settings.mcp_servers_file.strip()
    if configured:
        return Path(configured).expanduser()
    for candidate in (Path.cwd() / DEFAULT_FILENAME, app_root() / DEFAULT_FILENAME):
        if candidate.is_file():
            return candidate
    return None


def _require_str(entry: dict[str, Any], key: str, where: str) -> str:
    value = entry.get(key, "")
    if value is None:
        return ""
    if not isinstance(value, str):
        raise McpConfigError(f"{where}: '{key}' must be a string, got {type(value).__name__}")
    return value.strip()


#: `${VAR}` anywhere in a value is replaced by that environment variable.
_VAR_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def _dotenv_candidates() -> list[Path]:
    """`.env` files to consult, least specific first.

    A pip-installed user keeps `mcp_servers.yaml` and `.env` together in the
    app root and launches from wherever they happen to be, so the working
    directory alone is the wrong place to look: the key sits right beside the
    config that names it. The file beside the config wins over the app root,
    and the working directory wins over both, matching how `config_path`
    already prefers the closest file.
    """
    candidates = [app_root() / ".env"]
    configured = config_path()
    if configured is not None:
        candidates.append(configured.parent / ".env")
    candidates.append(Path.cwd() / ".env")

    seen: set[Path] = set()
    ordered = []
    for path in candidates:
        resolved = path.expanduser()
        if resolved not in seen:
            seen.add(resolved)
            ordered.append(resolved)
    return ordered


def _env_lookup() -> dict[str, str]:
    """Where `${VAR}` looks: the `.env` files, then the process environment.

    Settings reads `.env` through pydantic-settings, which parses the file
    itself rather than exporting it to `os.environ` — so a key that already
    works for the LLM providers would otherwise not resolve here. Reading both
    keeps one place for secrets, and a real environment variable still wins.
    """
    values: dict[str, str] = {}
    for path in _dotenv_candidates():
        values.update({k: v for k, v in dotenv_values(path).items() if v is not None})
    values.update(os.environ)
    return values


def _expand(
    value: str,
    lookup: Callable[[], dict[str, str]],
    where: str,
    name: str,
    key: str,
) -> str:
    """Substitute `${VAR}` so an API key stays out of the config file.

    An unset variable is an error rather than an empty string: a server that
    connects without its credentials fails later, somewhere far less obvious
    than the file that forgot to name the variable.

    `lookup` is deferred because the overwhelming majority of values hold no
    `${...}` at all, and the config is re-read several times per session.
    """
    if "${" not in value:
        return value

    missing: list[str] = []
    env = lookup()

    def replace(match: re.Match[str]) -> str:
        var = match.group(1)
        if var not in env:
            missing.append(var)
            return ""
        return env[var]

    expanded = _VAR_PATTERN.sub(replace, value)
    if missing:
        raise McpConfigError(
            f"{where} ({name}): '{key}' uses unset environment "
            f"variable(s): {', '.join(sorted(set(missing)))}"
        )

    # Checked against the template, not the result: an expanded value may
    # legitimately contain a `${`, and that is not the author's typo.
    leftover = _VAR_PATTERN.sub("", value)
    if "${" in leftover:
        raise McpConfigError(
            f"{where} ({name}): '{key}' has a placeholder that is not "
            f"`${{NAME}}`, where NAME is letters, digits and underscores — "
            f"nothing was substituted into {leftover[leftover.index('${') :][:40]!r}"
        )
    return expanded


def parse_server(entry: Any, where: str) -> ServerDef:
    """Validate one entry from the ``servers:`` list.

    Rejects the ambiguous combinations rather than guessing, because a server
    that silently starts with the wrong transport is far harder to diagnose
    than one that refuses to load.
    """
    if not isinstance(entry, dict):
        raise McpConfigError(f"{where}: each server must be a mapping, got {type(entry).__name__}")

    name = _require_str(entry, "name", where)
    if not name:
        raise McpConfigError(f"{where}: 'name' is required")

    lookup = functools.cache(_env_lookup)
    endpoint = _expand(_require_str(entry, "endpoint", where), lookup, where, name, "endpoint")
    module = _require_str(entry, "module", where)
    command = _expand(_require_str(entry, "command", where), lookup, where, name, "command")

    if not endpoint and not command:
        raise McpConfigError(f"{where} ({name}): needs either 'endpoint' or 'command'")
    if endpoint and command:
        raise McpConfigError(f"{where} ({name}): set 'endpoint' or 'command', not both")

    defn = ServerDef(
        name=name,
        endpoint=endpoint,
        module=module,
        command=command,
        args=tuple(
            _expand(arg, lookup, where, name, "args")
            for arg in _parse_args(entry.get("args"), where, name)
        ),
        headers={
            key: _expand(value, lookup, where, name, f"headers.{key}")
            for key, value in _parse_string_mapping(
                entry.get("headers"), "headers", where, name
            ).items()
        },
        env={
            key: _expand(value, lookup, where, name, f"env.{key}")
            for key, value in _parse_string_mapping(entry.get("env"), "env", where, name).items()
        },
        sampling=_parse_bool(entry.get("sampling"), where, name, "sampling", default=False),
        skills=_parse_bool(entry.get("skills"), where, name, "skills", default=True),
        instructions=_parse_bool(
            entry.get("instructions"), where, name, "instructions", default=True
        ),
        auth=_parse_auth(entry.get("auth"), where, name),
        scope=_parse_scope(entry.get("scope"), where, name),
    )

    if command and module:
        raise McpConfigError(f"{where} ({name}): 'module' does not apply to a 'command' server")
    if defn.headers and not defn.is_url:
        raise McpConfigError(f"{where} ({name}): 'headers' only applies to an HTTP endpoint")
    if defn.env and defn.is_url:
        # There is no subprocess to give an environment to. Silently dropping
        # it is how a remote server ends up connected and unauthenticated,
        # looking healthy in the servers panel — use 'headers' instead.
        raise McpConfigError(
            f"{where} ({name}): 'env' only applies to a subprocess server; "
            f"an HTTP endpoint takes 'headers'"
        )
    if endpoint and defn.args:
        raise McpConfigError(f"{where} ({name}): 'args' only applies to a 'command' server")
    if endpoint and not defn.is_url and not module:
        raise McpConfigError(
            f"{where} ({name}): a directory endpoint needs 'module' "
            f"(the Python module to run), or use 'command' instead"
        )
    if defn.is_url and module:
        raise McpConfigError(f"{where} ({name}): 'module' does not apply to an HTTP endpoint")
    _check_auth(defn, where)
    return defn


def _parse_args(raw: Any, where: str, name: str) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, list) or not all(isinstance(a, str) for a in raw):
        raise McpConfigError(f"{where} ({name}): 'args' must be a list of strings")
    return list(raw)


#: Accepted spellings for a YAML scalar that a template tool may have quoted.
_TRUE = frozenset({"true", "yes", "on", "1"})
_FALSE = frozenset({"false", "no", "off", "0"})


def _parse_bool(raw: Any, where: str, name: str, key: str, *, default: bool) -> bool:
    """Parse a true/false field without letting a quoted "false" mean True.

    `bool("false")` is True, so a template tool that quotes YAML scalars could
    silently grant a server access to the LLM. Anything unrecognised is refused
    rather than coerced.
    """
    if raw is None:
        return default
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        text = raw.strip().lower()
        if text in _TRUE:
            return True
        if text in _FALSE:
            return False
    raise McpConfigError(f"{where} ({name}): '{key}' must be true or false, got {raw!r}")


def _parse_string_mapping(raw: Any, key: str, where: str, name: str) -> dict[str, str]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise McpConfigError(f"{where} ({name}): '{key}' must be a mapping")

    values = {}
    for k, v in raw.items():
        # YAML reads `yes`, `no`, `on` and `off` as booleans, so an unquoted
        # `X-Debug: yes` would reach the server as Python's "True". Numbers
        # stringify to what the author wrote and are fine; a bool or a null is
        # a value they did not write, so ask for the quotes instead.
        if v is None or isinstance(v, bool):
            raise McpConfigError(
                f"{where} ({name}): '{key}.{k}' must be a string — "
                f"quote it if you meant the literal text"
            )
        values[str(k)] = str(v)
    return values


def _server_entries(path: Path) -> list[Any]:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise McpConfigError(f"{path}: no such file") from exc
    except (OSError, yaml.YAMLError) as exc:
        raise McpConfigError(f"{path}: {exc}") from exc

    if raw is None:
        return []
    if not isinstance(raw, dict) or "servers" not in raw:
        raise McpConfigError(f"{path}: expected a top-level 'servers:' list")
    entries = raw["servers"]
    if entries is None:
        return []
    if not isinstance(entries, list):
        raise McpConfigError(f"{path}: 'servers' must be a list")
    return entries


def _parse_server_entries(
    entries: list[Any], path: Path, *, strict: bool
) -> tuple[list[ServerDef], list[str]]:
    defs: list[ServerDef] = []
    errors: list[str] = []
    seen: set[str] = set()

    for i, entry in enumerate(entries):
        try:
            defn = parse_server(entry, f"{path}[{i}]")
            if defn.name in seen:
                raise McpConfigError(f"{path}[{i}] ({defn.name}): duplicate server name")
            seen.add(defn.name)
            defs.append(defn)
        except McpConfigError as exc:
            if strict:
                raise
            errors.append(str(exc))

    return defs, errors


def load_from_file(path: Path) -> list[ServerDef]:
    """Read and validate a servers file. Raises McpConfigError on any problem."""
    defs, _errors = _parse_server_entries(_server_entries(path), path, strict=True)
    return defs


def _load_from_file_tolerant(path: Path) -> tuple[list[ServerDef], list[str]]:
    """Read a servers file, keeping valid entries and returning per-entry errors."""
    return _parse_server_entries(_server_entries(path), path, strict=False)


def load_server_defs() -> tuple[list[ServerDef], list[str]]:
    """Return every configured server, plus any errors worth showing the user.

    Errors are returned rather than raised: a broken config file should not stop
    the built-in servers from connecting, but it must not pass unnoticed either
    — the caller surfaces these in the UI.
    """
    defs, errors = _builtin_defs()

    path = config_path()
    if path is None:
        return defs, errors

    try:
        extra, entry_errors = _load_from_file_tolerant(path)
    except McpConfigError as exc:
        _log_once(logging.ERROR, f"MCP server config ignored — {exc}")
        return defs, [*errors, str(exc)]

    for problem in entry_errors:
        _log_once(logging.ERROR, f"MCP server config entry ignored — {problem}")
    errors.extend(entry_errors)

    # A file entry with a built-in's name replaces it, so a user can override
    # or disable one without editing their environment.
    by_name = {defn.name: defn for defn in defs}
    for defn in extra:
        if defn.name in by_name:
            _log_once(logging.INFO, f"MCP server '{defn.name}' overridden by {path}")
        by_name[defn.name] = defn

    _log_once(logging.INFO, f"Loaded {len(extra)} MCP server definition(s) from {path}")
    return list(by_name.values()), errors
