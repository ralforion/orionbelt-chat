# SPDX-FileCopyrightText: RALFORION d.o.o.
#
# SPDX-License-Identifier: BUSL-1.1

"""MCP server configuration and lifecycle management."""

import logging
from collections.abc import Callable
from typing import Any

import httpx
from mcp.client.stdio import get_default_environment
from pydantic_ai.mcp import MCPToolset, StdioTransport, StreamableHttpTransport

from .dashboards import keep_table
from .file_uploads import process_tool_call as substitute_uploads
from .mcp_config import USER_AUTH, ServerDef, load_server_defs
from .mcp_elicitation import Prompt, make_elicitation_handler
from .mcp_sampling import enable_sampling_tools
from .providers import default_model_for, resolve_model
from .settings import settings

logger = logging.getLogger(__name__)

#: The signed-in user's bearer auth, given a server's scope: None for the
#: sign-in's own token, else a token for that scope alone.
UserAuth = Callable[[str | None], httpx.Auth]


async def process_tool_call(ctx: Any, call_tool: Any, name: str, tool_args: dict[str, Any]) -> Any:
    """pydantic-ai ``process_tool_call`` hook, wired into every MCP toolset.

    On the way in, ``@upload:`` handles become the uploaded file's content. On
    the way out, a result that holds a table is kept for dashboards and
    carries its id to the model (see :mod:`orionbelt_chat.dashboards`).
    """
    value = await substitute_uploads(ctx, call_tool, name, tool_args)
    return keep_table(name, value, args=tool_args)


def _is_url(value: str) -> bool:
    return value.startswith("http://") or value.startswith("https://")


def _resolve_sampling_model():
    """Resolve the env-configured default model used to answer MCP sampling calls."""
    if not settings.mcp_allow_sampling:
        logger.info("MCP sampling disabled via MCP_ALLOW_SAMPLING=false")
        return None
    provider = settings.default_provider
    if not provider:
        return None
    model_name = default_model_for(provider)
    if not model_name:
        return None
    try:
        model = resolve_model(provider, model_name)
    except ValueError as e:
        logger.warning("MCP sampling disabled — could not resolve default model: %s", e)
        return None
    logger.info("MCP sampling model: %s/%s", provider, model_name)
    return model


def get_sampling_model_label() -> str | None:
    """Return a human-readable label for the sampling model, or None if disabled."""
    if _resolve_sampling_model() is None:
        return None
    provider = settings.default_provider
    return f"{provider}/{default_model_for(provider)}"


def _subprocess_env(defn: ServerDef) -> dict[str, str] | None:
    """Merge a server's `env:` over the MCP SDK's default inherited variables.

    The SDK treats a supplied `env` as the subprocess's *whole* environment, so
    naming one variable silently drops HOME, PATH and the rest of the baseline
    the same server gets when `env:` is absent — a config that adds a key would
    otherwise take away everything else. Layering keeps the SDK's deliberate
    choice of a small safe subset, rather than the parent's entire environment,
    so a third-party server still never inherits the other keys this process
    holds.
    """
    if not defn.env:
        return None
    return {**get_default_environment(), **defn.env}


def _transport(
    defn: ServerDef, user_auth: UserAuth | None = None
) -> StreamableHttpTransport | StdioTransport:
    """Pick the transport a server definition describes.

    `user_auth` is attached only to a server configured with `auth: user`:
    the user's token goes to the servers that were chosen to act as the user,
    and to no other. Such a server with a `scope` gets a token for that scope.
    """
    if defn.command:
        return StdioTransport(
            command=defn.command,
            args=list(defn.args),
            env=_subprocess_env(defn),
        )
    if defn.is_url:
        return StreamableHttpTransport(
            url=defn.endpoint,
            headers=defn.headers or None,
            auth=(
                user_auth(defn.scope or None)
                if defn.auth == USER_AUTH and user_auth is not None
                else None
            ),
        )
    # A directory endpoint: run the named module inside that project, which is
    # how the two OrionBelt servers have always been launched.
    return StdioTransport(
        command="uv",
        args=["run", "--directory", defn.endpoint, "python", "-m", defn.module],
        env=_subprocess_env(defn),
    )


def _make_server(
    defn: ServerDef,
    sampling_model,
    elicitation_prompt: Prompt | None = None,
    user_auth: UserAuth | None = None,
) -> MCPToolset[Any]:
    # Sampling is enabled purely by passing a model: `_resolve_sampling_model`
    # already returns None when MCP_ALLOW_SAMPLING is false, which is what the
    # dropped `allow_sampling=` flag used to express.
    #
    # The per-server half of the same boundary lives here rather than in the
    # caller, so no future caller can hand a model to a server that did not ask
    # for one. A server only gets a sampling route back to the user's LLM if it
    # declares `sampling: true`.
    if not defn.sampling:
        sampling_model = None
    transport = _transport(defn, user_auth)
    # Installing a handler is what advertises the elicitation capability, so
    # with it off a server is told up front not to ask, rather than asking and
    # being refused.
    elicitation_handler = (
        make_elicitation_handler(defn.name, elicitation_prompt)
        if elicitation_prompt is not None and settings.mcp_allow_elicitation
        else None
    )
    return enable_sampling_tools(
        MCPToolset(
            transport,
            read_timeout=settings.mcp_request_timeout_seconds,
            max_retries=3,
            sampling_model=sampling_model,
            elicitation_handler=elicitation_handler,
            # Expands `@upload:` handles into the uploaded file's content, so a
            # dropped OBSL model or ontology reaches the server in full without
            # ever passing through the model's context; keeps tabular results
            # for dashboards, so their rows need not pass through it twice.
            process_tool_call=process_tool_call,
        )
    )


def servers_using_sampling() -> frozenset[str]:
    """Names of servers declared to issue MCP sampling/createMessage calls.

    The MCP protocol does not advertise this from the server side, so it stays
    a declaration: built-in for the OrionBelt servers, `sampling: true` for
    anything a user configures.
    """
    defs, _ = load_server_defs()
    return frozenset(defn.name for defn in defs if defn.sampling)


def servers_acting_as_user() -> frozenset[str]:
    """Names of servers configured with `auth: user`, which get the user's token."""
    defs, _ = load_server_defs()
    return frozenset(defn.name for defn in defs if defn.auth == USER_AUTH)


def servers_with_skills() -> frozenset[str]:
    """Names of servers whose `skill://` skills the agent is offered.

    On unless a server's entry says `skills: false`: a skill costs one catalog
    line until it is used, and its text reaches the model only as a tool result,
    the same footing as everything else the server returns.
    """
    defs, _ = load_server_defs()
    return frozenset(defn.name for defn in defs if defn.skills)


def servers_with_instructions() -> frozenset[str]:
    """Names of servers whose initialization instructions reach the model.

    On unless a server's entry says `instructions: false` — for a server whose
    instructions are long, or written for a different client.
    """
    defs, _ = load_server_defs()
    return frozenset(defn.name for defn in defs if defn.instructions)


def server_instructions(named_servers: list[tuple[str, Any]]) -> list[tuple[str, str]]:
    """``(name, instructions)`` for each connected server that sent some and may pass them on.

    Read after the servers are entered: the text arrives with the
    initialization handshake, and a toolset that never connected has none.
    """
    allowed = servers_with_instructions()
    found: list[tuple[str, str]] = []
    for name, server in named_servers:
        if name not in allowed:
            continue
        try:
            text = server.instructions
        except AttributeError:
            continue
        if isinstance(text, str) and text.strip():
            found.append((name, text.strip()))
    return found


def get_mcp_server_errors() -> list[str]:
    """Configuration problems worth showing the user, empty when all is well."""
    _, errors = load_server_defs()
    return errors


def get_mcp_servers_named(
    elicitation_prompt: Prompt | None = None,
    user_auth: UserAuth | None = None,
) -> list[tuple[str, MCPToolset[Any]]]:
    """Return (display_name, server) pairs for configured MCP servers.

    `elicitation_prompt` is how a server's questions reach the user; without
    one no server is offered elicitation. It is passed in rather than imported
    so this module stays free of the UI.

    `user_auth` carries the signed-in user's access token, for the servers
    configured with `auth: user` and only for those. Such a server is left out
    when there is no user: configuration already refuses `auth: user` without
    sign-in, so this is the last guard, not the expected path.

    A server only receives a sampling model if it declares `sampling: true`.
    MCP_ALLOW_SAMPLING remains the global kill switch — this is the per-server
    half of the same boundary, so attaching a third-party server cannot hand it
    a route back to your LLM budget by default.
    """
    sampling_model = _resolve_sampling_model()
    defs, _ = load_server_defs()
    named = []
    for defn in defs:
        if defn.auth == USER_AUTH and user_auth is None:
            logger.error(
                "MCP server '%s' left out: it acts as the user, and none is signed in", defn.name
            )
            continue
        named.append(
            (
                defn.name,
                _make_server(
                    defn,
                    sampling_model if defn.sampling else None,
                    elicitation_prompt,
                    user_auth,
                ),
            )
        )
    return named
