# SPDX-FileCopyrightText: RALFORION d.o.o.
#
# SPDX-License-Identifier: BUSL-1.1

"""OrionBelt Chat - Chainlit + Pydantic AI application entry point."""

import asyncio
import copy
import json
import logging
from typing import Any, NamedTuple

import chainlit as cl
from chainlit.context import local_steps
from chainlit.input_widget import Select, TextInput
from chainlit.types import CommandDict
from mcp.types import ErrorData
from pydantic_ai import Agent
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import (
    BinaryContent,
    FunctionToolCallEvent,
    FunctionToolResultEvent,
    PartDeltaEvent,
    PartStartEvent,
    TextPart,
    TextPartDelta,
)

from orionbelt_chat import sign_in
from orionbelt_chat.agent import make_agent
from orionbelt_chat.chart_renderer import UI_URI_PATTERN, render_chart_if_present
from orionbelt_chat.dashboards import (
    DASHBOARD_CARD,
    DASHBOARD_ELEMENT,
    DASHBOARD_SPEC,
    OPEN_DASHBOARD_ACTION,
    PANE_TITLE_PREFIX,
    SAVE_VIEW_ACTION,
    SHOW_DASHBOARD_TOOL,
    card_props,
    dashboard_props,
    session_results,
    with_hand_edits,
)
from orionbelt_chat.file_downloads import (
    extract_downloads_from_response,
    extract_downloads_from_tool_results,
)
from orionbelt_chat.file_uploads import (
    MAX_UPLOAD_MB,
    UPLOAD_ACCEPT,
    UploadedFile,
    augment_message,
    drain_pending_uploads,
    register_uploads,
)
from orionbelt_chat.mcp_sampling import get_sampling_callback, set_sampling_callback
from orionbelt_chat.mcp_servers import (
    get_mcp_server_errors,
    get_mcp_servers_named,
    get_sampling_model_label,
    server_instructions,
    servers_acting_as_user,
    servers_using_sampling,
    servers_with_skills,
)
from orionbelt_chat.mermaid_renderer import extract_mermaid_from_tool_results
from orionbelt_chat.provenance import APP_VERSION, mark_png, provenance_record
from orionbelt_chat.providers import PROVIDER_LABELS, default_model_for, models_for
from orionbelt_chat.settings import settings
from orionbelt_chat.skills import (
    DISABLED_SKILLS_COOKIE,
    LOAD_SKILL_TOOL,
    READ_SKILL_FILE_TOOL,
    SKILL_OUTCOME,
    ServerSkill,
    Skill,
    disabled_skills_from_cookie,
    discover_server_skills,
    discover_skills,
    merge_skills,
    parse_disabled_skills,
    skill_name,
    skill_uri,
)

logger = logging.getLogger(__name__)

logger.info("OrionBelt Chat v%s starting up", APP_VERSION)

# Sign-in with OpenID Connect, when OIDC_ISSUER is set. At import, because
# Chainlit reads its providers and callbacks once this module has loaded.
sign_in.register()

# Maximum characters to display in a Chainlit tool-call step output.
# Large MCP tool responses (e.g. SQL query results with many rows) can
# overwhelm the WebSocket/browser and stall the agent loop.  The model
# still receives the full content via pydantic-ai's internal history.
STEP_OUTPUT_LIMIT = 10_000
TOOL_CALL_TIMEOUT = settings.tool_call_timeout_seconds

# EU AI Act Art. 50(1): a natural person interacting with an AI system must be
# informed of that fact at the time of the first interaction.  Kept as a
# constant so the UI, the welcome screen and the tests all state it identically.
AI_DISCLOSURE = (
    "You are interacting with an AI assistant. "
    "Responses may contain errors and should be verified where appropriate."
)


def _current_model_label() -> str | None:
    """``provider/model`` for the active session, for provenance marking.

    Returns None outside a session (or before the model is chosen) so the
    record simply omits the field rather than naming a wrong model.
    """
    provider = cl.user_session.get("provider")
    model = cl.user_session.get("model")
    if not provider or not model:
        return None
    return f"{provider}/{model}"


def _split_tool_content(raw) -> tuple[str, list[BinaryContent]]:
    """Split tool return content into a text string and binary parts.

    Pydantic AI tool results may contain BinaryContent (e.g. BinaryImage)
    mixed with strings inside a list.  Returns the text portion (JSON-
    serialised for dicts/lists, str() otherwise) and any binary objects.
    """
    binaries: list[BinaryContent] = []
    if isinstance(raw, BinaryContent):
        return "", [raw]
    if isinstance(raw, list):
        text_parts = []
        for item in raw:
            if isinstance(item, BinaryContent):
                binaries.append(item)
            else:
                text_parts.append(item)
        if text_parts:
            if any(isinstance(p, (dict, list)) for p in text_parts):
                try:
                    text = json.dumps(text_parts)
                except TypeError:
                    text = "\n".join(str(p) for p in text_parts)
            else:
                text = "\n".join(str(p) for p in text_parts)
        else:
            text = ""
        return text, binaries
    if isinstance(raw, dict):
        try:
            return json.dumps(raw), binaries
        except TypeError:
            return str(raw), binaries
    return str(raw), binaries


class ToolResult(NamedTuple):
    """The fields the UI needs out of a tool-result event."""

    call_id: str
    tool_name: str | None
    text: str
    binaries: list[BinaryContent]
    content: str
    #: What the tool attached for the app, not the model — the skill tools put
    #: their outcome here (see `skills.SKILL_OUTCOME`).
    metadata: Any = None
    #: The tool failed: its text is the server's error, handed back to the model.
    is_error: bool = False


def _tool_result_fields(event: FunctionToolResultEvent) -> ToolResult:
    """Pull the display fields out of a tool-result event.

    A named helper rather than inline code because the branch that consumes it
    sits ~15 levels deep inside ``on_message``, out of reach of any test. It is
    also where Pydantic AI's event shape is pinned: this was ``event.result``
    until 2.x renamed it to ``event.part``, and nothing caught the break until
    the module came under mypy. Keep the attribute access here, and a unit test
    can fail on the next rename instead of a user's chat.
    """
    part = event.part
    text, binaries = _split_tool_content(part.content)
    return ToolResult(
        call_id=part.tool_call_id,
        tool_name=part.tool_name,
        text=text,
        binaries=binaries,
        # Fall back to the raw content so a result that carries no text (an
        # image, say) still logs and displays as something.
        content=text or str(part.content),
        metadata=getattr(part, "metadata", None),
        # A tool's error comes back as its result with this outcome (Pydantic
        # AI 2.x); `denied` and `interrupted` are the app's doing, not the tool's.
        is_error=getattr(part, "outcome", "success") in ("retried", "failed"),
    )


# ── Chainlit Chat Settings (sidebar UI) ───────────────────────────────────


def build_chat_settings(provider: str | None = None) -> list[cl.input_widget.InputWidget]:
    """Define the settings panel shown in the Chainlit sidebar."""
    prov = provider or settings.default_provider
    model_list = models_for(prov)
    return [
        Select(
            id="provider",
            label="LLM Provider",
            values=list(PROVIDER_LABELS.keys()),
            initial_value=prov,
            tooltip="Select your AI provider",
        ),
        Select(
            id="model",
            label="Model",
            values=model_list,
            initial_value=default_model_for(prov),
        ),
        TextInput(
            id="custom_model",
            label="Custom model name (overrides above)",
            initial="",
            placeholder="e.g. openrouter:google/gemini-2.5-pro or mlx-community/MyModel-4bit",
            tooltip="Leave empty to use the model selected above",
        ),
    ]


# ── Session lifecycle ──────────────────────────────────────────────────────


@cl.on_chat_start
async def on_start():
    """
    Called once per user session.
    Sets up the agent and starts MCP server connections.
    """
    # A session cookie can outlive the sign-in it came from; nothing starts
    # until the identity provider still vouches for the user.
    if problem := await sign_in.check_signed_in():
        await cl.Message(content=problem, author="System").send()
        return

    # Show settings panel
    await cl.ChatSettings(build_chat_settings()).send()

    # AI Act Art. 50(1) disclosure — sent before any agent work so it reaches
    # the user at the time of first interaction even when the agent or its
    # MCP servers fail to come up and no ready message follows.
    await cl.Message(content=AI_DISCLOSURE, author="System").send()

    # Read initial values
    provider = settings.default_provider
    model = default_model_for(provider)

    # Store in session
    cl.user_session.set("provider", provider)
    cl.user_session.set("model", model)
    cl.user_session.set("pydantic_history", None)
    # The skills this browser switched off last time, so the agent starts without them.
    cl.user_session.set("disabled_skills", disabled_skills_from_cookie(_cookie_header()))

    # Create agent and start MCP servers
    init_success = await _init_agent(provider, model)

    # Composer button — stays next to the message input for the whole session,
    # so a model or ontology can be attached at any point, not just at the start.
    await cl.context.emitter.set_commands([UPLOAD_COMMAND])

    if init_success:
        status_msg = cl.Message(
            content=(
                f"**OrionBelt® Analytics Assistant** ready.\n\n"
                f"Provider: `{provider}` | Model: `{model}`\n\n"
                f"{_status_info()}\n\n"
                f"Ask me anything about your data, or use **Upload** next to the message "
                f"box to attach an OBSL semantic model or an RDF ontology."
            ),
            # Each server's tool list, and the skills, opened by the pill naming it above.
            elements=_status_elements(),
        )
        await status_msg.send()
        cl.user_session.set("status_msg", status_msg)


# ── File uploads ───────────────────────────────────────────────────────────

# Rendered as a button in the composer (``button=True``).  Selecting it marks
# the next message, which `on_message` answers by opening the file picker
# before handing the turn to the agent.
UPLOAD_COMMAND: CommandDict = {
    "id": "Upload",
    "description": "Attach an OBSL semantic model (YAML/JSON) or an RDF ontology (Turtle)",
    "icon": "upload",
    "button": True,
    "persistent": False,
    "selected": False,
}


async def _announce_uploads(uploads: list[UploadedFile]) -> None:
    """Confirm what was stored and name the handle the model will use."""
    if not uploads:
        return
    lines = [
        f"- `{u.original_name}` — {u.kind}, {u.size_label} → handle `{u.handle}`" for u in uploads
    ]
    await cl.Message(
        content="Stored for this session:\n" + "\n".join(lines),
        author="System",
    ).send()


async def _prompt_for_upload() -> None:
    """Open the file picker and register whatever the user selects.

    Driven by the composer's Upload button.  Failures are reported but never
    raised: the turn continues to the agent either way, so a cancelled picker
    still gets the user's message answered.
    """
    files = await cl.AskFileMessage(
        content=(
            "Select an OBSL/OBML semantic model (YAML or JSON) or an RDF ontology "
            f"(Turtle/RDF-XML). Up to {MAX_UPLOAD_MB} MB per file."
        ),
        accept=UPLOAD_ACCEPT,
        max_size_mb=MAX_UPLOAD_MB,
        max_files=5,
        timeout=300,
    ).send()

    if not files:
        await cl.Message(content="No file uploaded.", author="System").send()
        return

    if not register_uploads(files):
        await cl.Message(
            content="That file could not be read as text — upload a UTF-8 YAML, JSON, or RDF file.",
            author="System",
        ).send()


async def _collect_uploads(message: cl.Message) -> str:
    """Register this turn's files and return the prompt to send the agent.

    Files reach the session two ways: dropped onto the message via the
    paperclip, which puts them in ``message.elements``, or picked through the
    composer's Upload button, which marks the message with the command instead.
    Either way they end up in the session registry under a handle; only that
    handle travels through the context, and the MCP toolsets expand it back
    into the full content at call time.
    """
    if message.command == UPLOAD_COMMAND["id"]:
        await _prompt_for_upload()
    register_uploads(message.elements)

    uploads = drain_pending_uploads()
    await _announce_uploads(uploads)
    return augment_message(message.content, uploads)


# What the chat shows in place of the elicitation form once it is answered.
# "Answered", not "Submitted": a form answer is validated after the card
# closes, and an invalid one is asked again rather than sent.
_ELICITATION_OUTCOMES = {
    "accept": "Answered.",
    "decline": "Declined.",
    "cancel": "Cancelled.",
}


async def ask_user(view: dict[str, Any]) -> dict[str, Any] | None:
    """Show an MCP elicitation to the user and wait for their answer.

    The ``prompt`` behind every server's elicitation handler (see
    ``mcp_elicitation.make_elicitation_handler``): renders the
    ``McpElicitation`` custom element and returns ``{"action", "content"}``,
    or None when the user did not answer in time.

    Serialized per chat session: Chainlit shows one pending question at a
    time, and a 2026-07-28 server can put several elicitations into a single
    ``InputRequiredResult``, which FastMCP dispatches concurrently.
    """
    lock = cl.user_session.get("elicitation_lock")
    if lock is None:
        lock = asyncio.Lock()
        cl.user_session.set("elicitation_lock", lock)
    async with lock:
        server = view["server"]
        request = (
            "needs a correction to your answer"
            if view.get("errors")
            else "is asking for your input"
        )
        ask = cl.AskElementMessage(
            content=f"MCP server `{server}` {request}.",
            element=cl.CustomElement(name="McpElicitation", props=view, display="inline"),
            author=server,
            timeout=settings.mcp_elicitation_timeout_seconds,
        )
        res = await ask.send()
        answer: dict[str, Any] | None
        if res is None:
            answer = None
            outcome = "No answer in time — cancelled."
        elif not res.get("submitted"):
            answer = {"action": "cancel"}
            outcome = _ELICITATION_OUTCOMES["cancel"]
        else:
            # Chainlit types the reply as `{submitted}` only; the rest is
            # whatever the element passed to submitElement().
            submitted: dict[str, Any] = dict(res)
            answer = {"action": submitted.get("action"), "content": submitted.get("content")}
            outcome = _ELICITATION_OUTCOMES.get(str(answer["action"]), "Cancelled.")
        ask.content = f"MCP server `{server}` asked for your input. {outcome}"
        await ask.update()
        return answer


def _wrap_sampling_for_chainlit(server, server_name: str) -> None:
    """Wrap the MCP toolset's sampling callback to render a Chainlit Step.

    Must be called BEFORE ``server.__aenter__()``: the callback is read out
    of the session kwargs when the session opens.

    No-op when the server does no sampling (``MCP_ALLOW_SAMPLING=false``, or
    no default model resolved), so there is nothing to render.
    """
    original = get_sampling_callback(server)
    if original is None:
        return

    async def wrapped(context, params):
        try:
            lines = []
            for m in getattr(params, "messages", []) or []:
                role = getattr(m, "role", "?")
                content = getattr(m, "content", m)
                text = getattr(content, "text", None)
                lines.append(f"**[{role}]** {text or content}")
            question = "\n\n".join(lines)
        except Exception:
            question = str(params)
        if len(question) > STEP_OUTPUT_LIMIT:
            question = question[:STEP_OUTPUT_LIMIT] + f"\n\n… (truncated — {len(question):,} chars)"

        # Prefer the in-flight tool step (sampling is fired from inside the
        # tool's execution); fall back to the run step if no tool is active.
        parent_id = cl.user_session.get("active_tool_step_id") or cl.user_session.get("run_step_id")
        step = cl.Step(name=f"Sampling: {server_name}", type="tool", parent_id=parent_id)
        await step.send()
        try:
            result = await original(context, params)
            # FastMCP's callback swallows handler exceptions and returns
            # ErrorData instead of raising, so failures arrive here, not in
            # the except branch below.
            if isinstance(result, ErrorData):
                step.output = (
                    f"**Prompt sent to model:**\n\n{question}\n\n---\n\n**Error:** {result.message}"
                )
                await step.update()
                return result
            content = getattr(result, "content", None)
            text = getattr(content, "text", None) if content is not None else None
            answer = text or str(result)
            if len(answer) > STEP_OUTPUT_LIMIT:
                answer = answer[:STEP_OUTPUT_LIMIT] + f"\n\n… (truncated — {len(answer):,} chars)"
            # Render as markdown (wraps naturally) instead of step.input (code block)
            step.output = (
                f"**Prompt sent to model:**\n\n{question}\n\n---\n\n**Model response:**\n\n{answer}"
            )
            await step.update()
            return result
        except Exception as e:
            step.output = f"**Prompt sent to model:**\n\n{question}\n\n---\n\n**Error:** {e}"
            await step.update()
            raise

    set_sampling_callback(server, wrapped)


async def _init_agent(provider: str, model: str) -> bool:
    """
    Connect MCP servers individually, create agent with the successful ones.

    Stores ``mcp_info`` in the session describing connectivity status.

    Returns:
        True if agent was created (even with partial MCP connectivity)
    """
    # Close previously connected MCP servers
    for _name, ctx in cl.user_session.get("mcp_contexts") or []:
        try:
            await ctx.__aexit__(None, None, None)
        except Exception:
            pass

    named_servers = get_mcp_servers_named(
        elicitation_prompt=ask_user, user_auth=sign_in.session_auth()
    )
    connected = []
    connected_names = []
    failed_names = []
    active_contexts: list[tuple[str, object]] = []

    # Connect each MCP server individually
    for name, server in named_servers:
        _wrap_sampling_for_chainlit(server, name)
        try:
            await server.__aenter__()
            connected.append(server)
            connected_names.append(name)
            active_contexts.append((name, server))
            logger.info("MCP server connected: %s", name)
        except Exception as e:
            logger.warning("MCP server failed: %s — %s", name, e)
            # A sign-in problem says what the user can do, not how the client failed.
            failed_names.append((name, sign_in.problem_from(e) or e))

    # Both listings ask every server, so they run side by side rather than
    # adding their waits together before the greeting can appear.
    tools, skills = await asyncio.gather(
        _collect_tools(active_contexts), _gather_skills(active_contexts)
    )
    cl.user_session.set("mcp_tools", tools)
    _update_mcp_info(connected_names, failed_names, tools)

    # Create agent with whatever servers connected
    try:
        agent = make_agent(
            provider,
            model,
            toolsets=connected,
            skills=_enabled_skills(skills),
            server_instructions=server_instructions(active_contexts),
        )
        cl.user_session.set("agent", agent)
        cl.user_session.set("mcp_contexts", active_contexts)
        return True
    except Exception as e:
        cl.user_session.set("agent", None)
        cl.user_session.set("mcp_contexts", [])
        await cl.Message(
            content=f"Failed to create agent: {e}",
            author="System",
        ).send()
        return False


#: A server that is connected but slow to answer `tools/list` must not hold up
#: the greeting; the inventory is a convenience, the connection is the point.
_TOOL_LIST_TIMEOUT = 10

#: Tool descriptions are written for a model, not a sidebar. One line each.
_TOOL_DESCRIPTION_CHARS = 140


async def _collect_tools(named_servers: list[tuple[str, Any]]) -> dict[str, list[Any] | None]:
    """List each connected server's tools; None where the listing failed.

    Also warms `MCPToolset`'s own tool cache, so the first message does not pay
    for the round trip this makes.
    """

    async def listing(name: str, server: Any) -> tuple[str, list[Any] | None]:
        try:
            return name, list(
                await asyncio.wait_for(server.list_tools(), timeout=_TOOL_LIST_TIMEOUT)
            )
        except Exception as e:
            # The server is connected either way — the agent will still reach
            # its tools, we just cannot show them here.
            logger.warning("Could not list tools for %s — %s", name, e)
            return name, None

    # Concurrently: the greeting waits on this, and serially a handful of
    # servers that are up but slow to answer would each add their own timeout
    # to how long the user stares at nothing. `gather` keeps the configured
    # order, so the list still reads the way the config does.
    return dict(await asyncio.gather(*(listing(name, server) for name, server in named_servers)))


#: Distinguishes "this server was never listed" from "its listing failed".
_UNLISTED = object()


def _tool_element_name(server: str, tools: list[Any]) -> str:
    """The pill's text — and the element's name, which is what links the two.

    Chainlit turns an element's name into a link wherever that name appears in
    the body of the message the element is attached to, so this string has to
    read as the label a user wants to click.
    """
    return f"{server} ({len(tools)} tool{'s' if len(tools) != 1 else ''})"


def _tool_inventory_markdown(tools: list[Any]) -> str:
    """One bullet per tool: its name, and the first line of its description.

    A server configured from `mcp_servers.yaml` is one someone chose without
    necessarily knowing what it offers, so the name alone is not much help.
    """
    lines = []
    for tool in tools:
        description = (getattr(tool, "description", None) or "").strip()
        first_line = description.splitlines()[0].strip() if description else ""
        if len(first_line) > _TOOL_DESCRIPTION_CHARS:
            first_line = first_line[: _TOOL_DESCRIPTION_CHARS - 1].rstrip() + "…"
        lines.append(f"- `{tool.name}`" + (f" — {first_line}" if first_line else ""))
    return "\n".join(lines)


def _tool_elements() -> list[Any]:
    """A side panel per server, opened by the pill carrying its name."""
    return [
        cl.Text(
            name=_tool_element_name(name, tools),
            content=_tool_inventory_markdown(tools),
            display="side",
        )
        for name, tools in (cl.user_session.get("mcp_tools") or {}).items()
        if tools
    ]


def _server_line(name: str, tools: Any, sampling: bool) -> str:
    """One bullet in the connected-servers list."""
    if isinstance(tools, list) and tools:
        # Bare, not in backticks: the pill styles itself, and a code span
        # around it would leave the link looking like two separate things.
        label = _tool_element_name(name, tools)
    elif tools is None:
        label = f"`{name}` (tools unavailable)"
    elif isinstance(tools, list):
        label = f"`{name}` (no tools)"
    else:
        label = f"`{name}`"
    return f"- {label}" + (" — uses sampling" if sampling else "")


async def _refresh_status_message() -> None:
    """Rewrite the greeting to the session's current servers, tools and model.

    It is the one message that stays on screen for the whole session, so
    leaving it on a stale listing means stale counts and pills that open the
    previous set of tools. Every path that changes what is connected — a model
    switch, either reconnect — ends here.
    """
    status_msg = cl.user_session.get("status_msg")
    if not status_msg:
        return
    provider = cl.user_session.get("provider")
    model = cl.user_session.get("model")
    status_msg.elements = _status_elements()
    status_msg.content = (
        f"**OrionBelt® Analytics Assistant** ready.\n\n"
        f"Provider: `{provider}` | Model: `{model}`\n\n"
        f"{_status_info()}\n\n"
        f"Ask me anything about your data."
    )
    await status_msg.update()


# ── Agent skills ───────────────────────────────────────────────────────────


async def _gather_skills(named_servers: list[tuple[str, Any]]) -> list[Skill]:
    """Local skills, then each connected server's; kept, with any problems, for the greeting.

    Run on every agent build — session start, model switch, either reconnect —
    so an added or edited skill shows up without a restart, and the greeting
    lists exactly what the agent was given.
    """
    local, errors = discover_skills()
    allowed = servers_with_skills()

    async def listing(name: str, server: Any) -> tuple[list[ServerSkill], list[str]]:
        try:
            return await asyncio.wait_for(
                discover_server_skills(name, server), timeout=_TOOL_LIST_TIMEOUT
            )
        except Exception as e:
            # Connected either way; it just goes without skills this session.
            logger.warning("Could not list skills for %s — %s", name, e)
            return [], []

    listings = await asyncio.gather(
        *(listing(name, server) for name, server in named_servers if name in allowed)
    )
    for _found, problems in listings:
        errors.extend(problems)
    skills, duplicates = merge_skills(local, *(found for found, _ in listings))
    for problem in duplicates:
        logger.warning("Skill ignored — %s", problem)
    errors.extend(duplicates)

    cl.user_session.set("skills", skills)
    cl.user_session.set("skill_errors", errors)
    return skills


def _skill_source(skill: Skill) -> str:
    """Where a server's skill came from, as markdown after its name; nothing for a local one."""
    return f" _(from {skill.server_name})_" if isinstance(skill, ServerSkill) else ""


def _skill_origin(skill: Skill) -> str:
    """The short label naming where a skill came from."""
    return skill.server_name if isinstance(skill, ServerSkill) else "local"


def _skills_info() -> str:
    """A warning line for each skill that was skipped, and why.

    The skills themselves are listed by the checklist under the greeting; a
    skill the user meant to add but mis-wrote would otherwise just be missing
    from it, with nothing saying why.
    """
    return "\n\n".join(
        f"⚠️ Skill ignored — {problem}" for problem in cl.user_session.get("skill_errors") or []
    )


#: Names both the custom element (public/elements/SkillsPanel.jsx) and what it renders.
SKILLS_PANEL = "SkillsPanel"

#: The action the checklist calls with the skills it has switched off.
SKILLS_ACTION = "skill_selection"


def _skill_elements() -> list[Any]:
    """The skills checklist shown under the greeting; nothing when there are no skills."""
    skills: list[Skill] = cl.user_session.get("skills") or []
    if not skills:
        return []
    disabled = cl.user_session.get("disabled_skills") or frozenset()
    return [
        cl.CustomElement(
            name=SKILLS_PANEL,
            display="inline",
            props={
                "skills": [
                    {"name": s.name, "description": s.description, "source": _skill_origin(s)}
                    for s in skills
                ],
                "disabled": sorted(s.name for s in skills if s.name in disabled),
                "cookie": DISABLED_SKILLS_COOKIE,
                "action": SKILLS_ACTION,
            },
        )
    ]


def _enabled_skills(skills: list[Skill]) -> list[Skill]:
    """*skills* without the ones switched off in the checklist."""
    disabled = cl.user_session.get("disabled_skills") or frozenset()
    return [s for s in skills if s.name not in disabled]


def _cookie_header() -> str | None:
    """The ``Cookie`` header the chat's connection was opened with, if any."""
    environ = getattr(cl.context.session, "environ", None)
    value = environ.get("HTTP_COOKIE") if isinstance(environ, dict) else None
    return value if isinstance(value, str) else None


@cl.action_callback(SKILLS_ACTION)
async def on_skill_selection(action: cl.Action) -> dict[str, bool]:
    """Apply the checklist: rebuild the agent with only the skills left ticked.

    The history is kept, unlike on a model switch: nothing in it depends on
    which skills are on. A skill switched off after it was loaded stays in
    the history the model has already read; it just cannot be loaded again.
    """
    disabled = parse_disabled_skills(action.payload.get("disabled"))
    if disabled == cl.user_session.get("disabled_skills"):
        return {"applied": True}
    cl.user_session.set("disabled_skills", disabled)

    # No agent yet (or its creation failed): the choice is stored, and the
    # next build picks it up.
    if cl.user_session.get("agent") is None:
        return {"applied": False}
    contexts: list[tuple[str, Any]] = cl.user_session.get("mcp_contexts") or []
    try:
        agent = make_agent(
            cl.user_session.get("provider"),
            cl.user_session.get("model"),
            toolsets=[server for _, server in contexts],
            skills=_enabled_skills(cl.user_session.get("skills") or []),
            server_instructions=server_instructions(contexts),
        )
    except Exception as e:
        logger.warning("Could not apply the skill selection — %s", e)
        return {"applied": False}
    cl.user_session.set("agent", agent)
    logger.info("Skills switched off for this chat: %s", ", ".join(sorted(disabled)) or "none")
    return {"applied": True}


def _status_info() -> str:
    """Everything the greeting reports between the model line and the prompt."""
    mcp_info = cl.user_session.get("mcp_info", "")
    skills_info = _skills_info()
    return f"{mcp_info}\n\n{skills_info}" if skills_info else f"{mcp_info}"


def _status_elements() -> list[Any]:
    """Every side panel the greeting's pills open."""
    return _tool_elements() + _skill_elements()


def _tool_step_name(tool_name: str, tool_args: Any) -> str:
    """The step title for a tool call; a skill is named, not filed under its tool.

    "load_skill" says that a skill was used, never which. The arguments are
    the model's, so anything unexpected falls back to the tool's own name.
    """
    args = tool_args if isinstance(tool_args, dict) else {}
    reference = args.get("name")
    if tool_name not in (LOAD_SKILL_TOOL, READ_SKILL_FILE_TOOL) or not isinstance(reference, str):
        return tool_name
    name = skill_name(reference)
    if not name:
        return tool_name
    if tool_name == LOAD_SKILL_TOOL:
        return f"Skill: {name}"
    path = args.get("path")
    if not isinstance(path, str) or not path.strip():
        return tool_name
    return f"Skill file: {name} › {path.strip().removeprefix(skill_uri(name, ''))}"


def _skill_outcome(result: ToolResult) -> dict[str, Any] | None:
    """The outcome a skill tool attached to its result; None for any other result."""
    if result.tool_name not in _SKILL_TOOLS or not isinstance(result.metadata, dict):
        return None
    outcome = result.metadata.get(SKILL_OUTCOME)
    return outcome if isinstance(outcome, dict) else None


def _loaded_skill(result: ToolResult) -> str | None:
    """The skill a successful `load_skill` loaded, as resolved; None for anything else.

    Taken from the outcome, not the text: a call made with a `skill://` URI
    still names the skill, and a failure never does.
    """
    outcome = _skill_outcome(result)
    if result.tool_name != LOAD_SKILL_TOOL or not outcome or outcome.get("ok") is not True:
        return None
    name = outcome.get("name")
    return name if isinstance(name, str) else None


def _skills_used_line(names: list[str]) -> str:
    """The note under an answer naming the skills loaded while writing it."""
    by_name = {s.name: s for s in cl.user_session.get("skills") or []}
    used = []
    for name in dict.fromkeys(names):  # each once, first use first
        skill = by_name.get(name)
        used.append(f"`{name}`" + (_skill_source(skill) if skill else ""))
    label = "Skill used" if len(used) == 1 else "Skills used"
    return f"_{label}:_ " + ", ".join(used)


def _update_mcp_info(
    connected_names: list[str],
    failed_names: list[tuple[str, Exception | str]] | None = None,
    tools: dict[str, list[Any] | None] | None = None,
):
    """Update the mcp_info session variable."""
    parts = []
    sampling_servers = servers_using_sampling()
    tools = tools or {}
    if connected_names:
        server_list = "\n".join(
            _server_line(n, tools.get(n, _UNLISTED), n in sampling_servers) for n in connected_names
        )
        parts.append(f"Connected MCP servers:\n{server_list}")
    if failed_names:
        fail_list = "\n".join(f"- `{n}`: {e}" for n, e in failed_names)
        parts.append(f"Failed to connect:\n{fail_list}")
    if not connected_names and not failed_names:
        parts.append("No MCP servers configured.")

    # A server the user meant to add but mis-declared would otherwise just be
    # absent from the list above, with nothing saying why.
    for problem in get_mcp_server_errors():
        parts.append(f"⚠️ MCP server config ignored — {problem}")

    sampling_label = get_sampling_model_label()
    if sampling_label:
        parts.append(f"Sampling Model: `{sampling_label}`")
    else:
        parts.append("Sampling Model: _disabled_")

    cl.user_session.set("mcp_info", "\n\n".join(parts))


@cl.on_stop
async def on_stop():
    """Called when the user clicks the stop button or presses Escape."""
    logger.info("User stopped the current task.")


@cl.on_chat_end
async def on_end():
    """Clean up MCP server subprocesses when session ends."""
    for _name, ctx in cl.user_session.get("mcp_contexts") or []:
        try:
            await ctx.__aexit__(None, None, None)
        except Exception:
            pass


# ── Settings change handler ────────────────────────────────────────────────


@cl.on_settings_edit
async def on_settings_edit(settings_values: dict):
    """
    Fires on-the-fly while the user edits any widget in the settings panel
    (before clicking Confirm).  When the provider dropdown changes, re-send
    the ChatSettings with the matching model list so the Model dropdown
    updates immediately.
    """
    new_provider = settings_values.get("provider")
    if not new_provider:
        return
    prev_provider = cl.user_session.get("provider", settings.default_provider)
    if new_provider != prev_provider:
        await cl.ChatSettings(build_chat_settings(new_provider)).send()


@cl.on_settings_update
async def on_settings_update(settings_values: dict):
    """
    Called when the user changes provider/model in the sidebar.
    Rebuilds the agent with the new model.
    """
    provider = settings_values.get("provider", settings.default_provider)
    custom_model = (settings_values.get("custom_model") or "").strip()
    selected_model = settings_values.get("model", default_model_for(provider))

    # If the selected model doesn't belong to the new provider, fall back
    # to that provider's env-configured default (safety net).
    provider_models = models_for(provider)
    if not custom_model and selected_model not in provider_models:
        selected_model = default_model_for(provider)

    model = custom_model if custom_model else selected_model

    cl.user_session.set("provider", provider)
    cl.user_session.set("model", model)
    cl.user_session.set("pydantic_history", None)  # clear history on model change

    await cl.Message(
        content=f"Switching to `{provider}` / `{model}`...",
        author="System",
    ).send()

    init_success = await _init_agent(provider, model)

    if init_success:
        # _init_agent already created/updated the status_msg with MCP info
        # Just send a confirmation
        await cl.Message(
            content=f"Now using `{model}` via `{provider}`.",
            author="System",
        ).send()

        # Also update the original header status message if it exists
        await _refresh_status_message()


# ── Message handler ────────────────────────────────────────────────────────


# ── History trimming ──────────────────────────────────────────────────────

# Maximum characters to keep for a single tool result in older history messages.
# Recent messages (last HISTORY_KEEP_RECENT) are never trimmed.
TOOL_RESULT_TRIM_LIMIT = 500
HISTORY_KEEP_RECENT = 6  # keep last N messages untrimmed

# Transient tools whose results are consumed once and not needed later in the
# analytical journey.  These are trimmed more aggressively (even in recent
# messages) to free context for structural results the model needs to retain.
_TRANSIENT_TOOLS: set[str] = {
    "sample_table_data",
    "get_table_details",
    "suggest_semantic_names",
    "get_obml_reference",
    "validate_model",
    "connect_database",
    "list_schemas",
}
_TRANSIENT_TRIM_LIMIT = 200

# Results that are never trimmed, however old. A loaded skill is the
# instructions the model is following for the rest of the task; cut to 500
# characters it would carry on without them and never know to reload them.
_PINNED_TOOLS: set[str] = {LOAD_SKILL_TOOL}


def _trim_limit_for_tool(tool_name: str | None, is_recent: bool) -> int | None:
    """Return the char limit for a tool result, or None to keep it intact."""
    if tool_name in _PINNED_TOOLS:
        return None
    if tool_name in _TRANSIENT_TOOLS:
        return _TRANSIENT_TRIM_LIMIT
    if not is_recent:
        return TOOL_RESULT_TRIM_LIMIT
    return None


def _trim_history(messages: list) -> list:
    """Return a copy of *messages* with old, large tool results truncated.

    This frees up context window for the model so it can compose complex
    tool arguments (like full OBML YAML) without drowning in earlier results.

    Transient tool results (exploratory data, one-shot references) are trimmed
    aggressively regardless of age.  Structural tool results (schema analysis,
    model descriptions, query results) are only trimmed when they fall outside
    the recent window.
    """
    if not messages:
        return messages

    cutoff = max(0, len(messages) - HISTORY_KEEP_RECENT)
    trimmed = []
    trimmed_count = 0

    for idx, msg in enumerate(messages):
        is_recent = idx >= cutoff

        parts = getattr(msg, "parts", None)
        if parts is None:
            trimmed.append(msg)
            continue

        needs_trim = False
        for part in parts:
            if type(part).__name__ == "ToolReturnPart":
                tool_name = getattr(part, "tool_name", None)
                limit = _trim_limit_for_tool(tool_name, is_recent)
                if limit is not None:
                    content = getattr(part, "content", "")
                    if isinstance(content, str) and len(content) > limit:
                        needs_trim = True
                        break

        if not needs_trim:
            trimmed.append(msg)
            continue

        msg_copy = copy.deepcopy(msg)
        new_parts = []
        for part in msg_copy.parts:
            if type(part).__name__ == "ToolReturnPart":
                tool_name = getattr(part, "tool_name", None)
                limit = _trim_limit_for_tool(tool_name, is_recent)
                if limit is not None:
                    content = getattr(part, "content", "")
                    if isinstance(content, str) and len(content) > limit:
                        part.content = (
                            content[:limit] + f"\n\n… (trimmed — {len(content):,} chars total)"
                        )
                        trimmed_count += 1
            new_parts.append(part)
        msg_copy.parts = new_parts
        trimmed.append(msg_copy)

    if trimmed_count:
        logger.info("Trimmed %d tool results to save context space.", trimmed_count)

    return trimmed


# ── MCP reconnection helpers ──────────────────────────────────────────────

_MCP_ERROR_PHRASES = (
    "Session terminated",
    "session expired",
    "McpError",
    "Connection refused",
    "Connection reset",
    "Server disconnected",
    "EOF",
    "Broken pipe",
    "stream has been closed",
)

#: The skill tools: function tools of this app, whose results are skill text.
_SKILL_TOOLS = frozenset({LOAD_SKILL_TOOL, READ_SKILL_FILE_TOOL})


def _signals_session_loss(result: ToolResult) -> bool:
    """Whether a tool result reads like a dropped MCP session.

    A skill's text is its author's, returned verbatim: a shell example with
    `cat <<EOF`, or a troubleshooting note that opens "Error: Connection
    refused", is not a closed stream — and treating it as one abandoned the
    answer to reconnect. So a skill result counts only when the tool's own
    outcome says the read failed, which is where a server skill whose session
    died says so. The outcome travels as metadata, apart from the text.
    """
    if result.tool_name in _SKILL_TOOLS:
        outcome = _skill_outcome(result)
        if not outcome or outcome.get("ok") is not False:
            return False
    return any(phrase in result.content for phrase in _MCP_ERROR_PHRASES)


#: Each dashboard's card in the chat, by dashboard id, to update on a redraw.
_CARDS_KEY = "dashboard_cards"


async def _show_dashboard(result: ToolResult, provenance: dict) -> Any | None:
    """Open the dashboard a ``show_dashboard`` call laid out, in the side pane.

    Returns the card that stands for a new dashboard in the chat; None for a
    dashboard redrawn in place, whose card is updated instead, and for any
    other result. The rows come from the session's kept results, not from
    the call: the model named them by id.
    """
    if result.tool_name != SHOW_DASHBOARD_TOOL or not isinstance(result.metadata, dict):
        return None
    spec = result.metadata.get(DASHBOARD_SPEC)
    store = session_results()
    if not isinstance(spec, dict) or store is None:
        return None
    props = dashboard_props(spec, store, provenance, settings.perspective_cdn_url)
    if props is None:
        return None
    dashboard_id = spec["dashboard_id"]
    revision = store.keep_dashboard(dashboard_id, props)
    await _open_in_side_pane(dashboard_id, props, revision)

    cards: dict[str, Any] = cl.user_session.get(_CARDS_KEY) or {}
    card = cards.get(dashboard_id)
    if card is not None:
        card.props = card_props(dashboard_id, props)
        card.content = json.dumps(card.props)
        # Not yet sent when the model redraws a dashboard it made this turn:
        # it goes with the answer, as it is now.
        if card.for_id:
            await card.update()
        return None
    card = cl.CustomElement(
        name=DASHBOARD_CARD, props=card_props(dashboard_id, props), display="inline"
    )
    cards[dashboard_id] = card
    cl.user_session.set(_CARDS_KEY, cards)
    return card


#: The dashboard element last sent to the side pane, to take back out.
_SIDE_PANE_KEY = "dashboard_in_side_pane"


async def _open_in_side_pane(dashboard_id: str, props: dict[str, Any], revision: int) -> None:
    """Show a dashboard in the pane beside the chat, in place of what it showed.

    Through `cl.ElementSidebar`, with an inline element: Chainlit merges every
    `display="side"` element into one view (the servers' tool lists are
    some), which public/header.js then closes as unrequested. The title's
    prefix is how header.js knows this one was asked for.

    Keyed by the dashboard's revision, so opening the one already shown
    leaves it as it is, with the user's changes, while the model's redrawing
    of it replaces it. The element sent last time is taken back out of the
    page's element list, or every open would leave its rows there. Not
    persisted: the rows would go into the thread's history with every open.
    """
    sent = cl.user_session.get(_SIDE_PANE_KEY)
    if sent is not None:
        await sent.remove()
    element = cl.CustomElement(
        name=DASHBOARD_ELEMENT,
        props={**props, "id": dashboard_id, "revision": revision, "save_action": SAVE_VIEW_ACTION},
        display="inline",
    )
    await cl.ElementSidebar.set_title(PANE_TITLE_PREFIX + (props["title"] or "untitled"))
    await cl.ElementSidebar.set_elements([element], key=f"{dashboard_id}:{revision}")
    cl.user_session.set(_SIDE_PANE_KEY, element)


@cl.action_callback(OPEN_DASHBOARD_ACTION)
async def on_open_dashboard(action: cl.Action) -> dict[str, bool]:
    """A dashboard's card in the chat asks to open it again."""
    store = session_results()
    dashboard_id = str(action.payload.get("id", ""))
    props = store.dashboard(dashboard_id) if store else None
    if store is None or props is None:
        # A chat resumed from history, or one past MAX_DASHBOARDS since.
        await cl.context.emitter.send_toast(
            "This dashboard is no longer kept in this chat. Ask for it again.", "warning"
        )
        return {"opened": False}
    await _open_in_side_pane(dashboard_id, props, store.revision(dashboard_id))
    return {"opened": True}


@cl.action_callback(SAVE_VIEW_ACTION)
async def on_save_dashboard_view(action: cl.Action) -> dict[str, bool]:
    """A dashboard sends a view the user changed by hand.

    Kept, so reopening the dashboard shows it as the user left it, and the
    model hears of it with the user's next message (see `with_hand_edits`).
    """
    store = session_results()
    payload = action.payload
    try:
        revision, index = int(payload["revision"]), int(payload["view"])
    except (KeyError, TypeError, ValueError):
        return {"saved": False}
    dashboard_id = str(payload.get("id", ""))
    saved = store is not None and store.save_view(
        dashboard_id, revision, index, payload.get("config")
    )
    logger.info(
        "Hand edit of dashboard %s view %d %s", dashboard_id, index, saved and "saved" or "refused"
    )
    return {"saved": saved}


def _tool_server(tool_name: str | None) -> str | None:
    """The connected server offering `tool_name`, from the session's tool listing."""
    for server, tools in (cl.user_session.get("mcp_tools") or {}).items():
        if tools and any(getattr(tool, "name", None) == tool_name for tool in tools):
            return server
    return None


class _SignInAgainError(Exception):
    """Ends a turn's tool calls when a server needs the user to sign in again.

    Raised out of the tool-event stream rather than broken out of it: Pydantic
    AI runs a stream left with `break` to its end, so the turn would wait on
    every other tool still in flight. Closed by an exception, the stream
    cancels them.
    """


def _sign_in_again(result: ToolResult, server: str | None) -> str | None:
    """What to tell the user when `server` needs them to sign in again, else None.

    Only for a server acting as the user: signing in to the chat again is
    what it needs. Any other server saying the same means its own credential
    (a BI token, say), which a new sign-in here would not change.
    """
    if server is None:
        return None
    # The text first: it is cheap, and every tool result passes through here.
    again = sign_in.sign_in_again_from(result.text or result.content, is_error=result.is_error)
    if again is None or server not in servers_acting_as_user():
        return None
    return sign_in.sign_in_again_message(server, again)


def _in_configured_order(
    servers: list[tuple[str, Any]], configured: list[str]
) -> list[tuple[str, Any]]:
    """*servers* in the order the configuration lists them; unknown names last, as given."""
    rank = {name: i for i, name in enumerate(configured)}
    return sorted(servers, key=lambda item: rank.get(item[0], len(rank)))


_MCP_ERROR_TYPES = (
    ConnectionError,
    ConnectionResetError,
    BrokenPipeError,
    EOFError,
    OSError,
)


_MODEL_HTTP_HINTS = {
    401: "Authentication failed — check the API key for this provider.",
    402: "Out of credits or quota exceeded for this provider.",
    403: "Access denied — the API key may not be allowed to use this model.",
    404: "Model not found — verify the selected model is still available.",
    408: "Provider timed out — try again or pick a different model.",
    413: "Request too large — shorten the message or trim history.",
    429: "Rate limit hit — wait a moment and try again.",
}


def _extract_body_message(body) -> str:
    """Pull the human-readable message out of an OpenAI / provider error body."""
    if isinstance(body, dict):
        inner = body.get("error") if isinstance(body.get("error"), dict) else body
        if isinstance(inner, dict):
            msg = inner.get("message")
            if msg:
                return str(msg).strip()
    if isinstance(body, str):
        return body.strip()
    return ""


def _hint_for_status(status: int | None) -> str:
    if status is None:
        return "Provider returned an error."
    if status in _MODEL_HTTP_HINTS:
        return _MODEL_HTTP_HINTS[status]
    return "Provider error." if status >= 500 else f"Provider returned HTTP {status}."


def _format_model_http_error(err: ModelHTTPError) -> str:
    detail = _extract_body_message(err.body)
    parts = [f"**{_hint_for_status(err.status_code)}**", f"Model: `{err.model_name}`"]
    if detail:
        parts.append(detail)
    return "\n\n".join(parts)


def _format_provider_error(exc: BaseException) -> str | None:
    """Walk the cause chain for a model/provider error; format if found."""
    cur: BaseException | None = exc
    while cur is not None:
        if isinstance(cur, ModelHTTPError):
            return _format_model_http_error(cur)
        body = getattr(cur, "body", None)
        if body is not None:
            detail = _extract_body_message(body) or str(cur).strip()
            status = getattr(cur, "status_code", None)
            parts = [f"**{_hint_for_status(status)}**"]
            if detail:
                parts.append(detail)
            return "\n\n".join(parts)
        cur = cur.__cause__ if cur.__cause__ is not cur else None
    return None


def _is_mcp_session_error(exc: BaseException) -> bool:
    """Walk the exception chain looking for MCP / connection-loss signals."""
    cur: BaseException | None = exc
    while cur is not None:
        text = str(cur)
        if any(phrase in text for phrase in _MCP_ERROR_PHRASES):
            return True
        if isinstance(cur, _MCP_ERROR_TYPES):
            return True
        # Empty exception message from MCP transport failures
        if not text.strip() and type(cur).__module__ and "mcp" in type(cur).__module__:
            return True
        cur = cur.__cause__ if cur.__cause__ is not cur else None
    # Empty error with no cause — likely a transport-level failure
    if not str(exc).strip():
        return True
    return False


async def _reconnect_mcp() -> bool:
    """Test each MCP server, reconnect only the failed ones.

    Returns True if all servers are healthy after reconnection.
    """
    current_contexts: list[tuple[str, Any]] = cl.user_session.get("mcp_contexts") or []
    if not current_contexts:
        # No servers to reconnect — fall back to full init
        return await _full_reconnect_mcp()

    healthy: list[tuple[str, Any]] = []
    failed_names: list[str] = []

    for name, server in current_contexts:
        try:
            await asyncio.wait_for(server.list_tools(), timeout=5)
            healthy.append((name, server))
            logger.info("MCP server healthy: %s", name)
        except Exception:
            logger.warning("MCP server down: %s", name)
            failed_names.append(name)
            try:
                await server.__aexit__(None, None, None)
            except Exception:
                pass

    if not failed_names:
        logger.info("All MCP servers healthy — no reconnection needed")
        return True

    await cl.Message(
        content=f"MCP server connection lost: {', '.join(failed_names)}. Reconnecting …",
        author="System",
    ).send()

    # Reconnect only failed servers
    named_servers = get_mcp_servers_named(
        elicitation_prompt=ask_user, user_auth=sign_in.session_auth()
    )
    reconnected: list[str] = []
    still_failed: list[tuple[str, Exception | str]] = []
    for name, server in named_servers:
        if name not in failed_names:
            continue
        try:
            await server.__aenter__()
            healthy.append((name, server))
            reconnected.append(name)
            logger.info("MCP server reconnected: %s", name)
        except Exception as e:
            logger.warning("MCP server reconnect failed: %s — %s", name, e)
            still_failed.append((name, sign_in.problem_from(e) or e))

    # Back into configured order: `healthy` lists the servers that stayed up
    # first, and the order settles which of two servers' same-named skills wins
    # (and how the greeting lists them) — a reconnect must not change either.
    healthy = _in_configured_order(healthy, [name for name, _ in named_servers])
    connected_names = [n for n, _ in healthy]
    # A reconnected server has a cold tool cache, and may not even expose the
    # same tools it did before, so this is a fresh listing rather than the map
    # the session already holds.
    # Skills likewise: a server skill reads through the toolset it was listed
    # from, and a reconnected server is a new toolset.
    tools, skills = await asyncio.gather(_collect_tools(healthy), _gather_skills(healthy))
    cl.user_session.set("mcp_tools", tools)
    _update_mcp_info(connected_names, still_failed, tools)

    # Rebuild agent with the mix of healthy + reconnected servers
    provider = cl.user_session.get("provider")
    model = cl.user_session.get("model")
    try:
        toolsets = [s for _, s in healthy]
        agent = make_agent(
            provider,
            model,
            toolsets=toolsets,
            skills=_enabled_skills(skills),
            server_instructions=server_instructions(healthy),
        )
        cl.user_session.set("agent", agent)
        cl.user_session.set("mcp_contexts", healthy)
    except Exception as e:
        await cl.Message(content=f"Failed to create agent: {e}", author="System").send()
        return False

    mcp_info = cl.user_session.get("mcp_info", "")
    status = f"Reconnected: {', '.join(reconnected)}." if reconnected else ""
    if still_failed:
        status += f" Still down: {', '.join(n for n, _ in still_failed)}."
    # The refreshed counts are only pills if the elements travel with the
    # message naming them; the greeting above still carries the stale set, so
    # it is rebuilt too rather than left pointing at the previous listing.
    await cl.Message(
        content=f"{status} {mcp_info}".strip(),
        elements=_tool_elements(),
        author="System",
    ).send()
    await _refresh_status_message()
    return not still_failed


async def _full_reconnect_mcp() -> bool:
    """Full reconnection — close everything and reinitialise."""
    await cl.Message(content="MCP server connection lost. Reconnecting …", author="System").send()
    provider = cl.user_session.get("provider")
    model = cl.user_session.get("model")
    if await _init_agent(provider, model):
        mcp_info = cl.user_session.get("mcp_info", "")
        await cl.Message(
            content=f"Reconnected. {mcp_info}",
            elements=_tool_elements(),
            author="System",
        ).send()
        await _refresh_status_message()
        return True
    await cl.Message(
        content="Reconnection failed. Check that MCP servers are running.", author="System"
    ).send()
    return False


# ── Message handler ────────────────────────────────────────────────────────


@cl.action_callback("retry_message")
async def on_retry(action: cl.Action):
    """Resubmit the last user message after a model/provider error."""
    await action.remove()
    content = cl.user_session.get("retry_content")
    if not content:
        await cl.Message(content="Nothing to retry.", author="System").send()
        return
    await on_message(cl.Message(content=content, author="User"))


@cl.on_message
async def on_message(message: cl.Message, *, _retried: bool = False):
    """
    Main handler. Iterates the Pydantic AI agent graph node-by-node,
    streaming text deltas and showing tool call steps in the Chainlit UI.

    Uses agent.iter() instead of run_stream_events() to avoid the anyio
    rendezvous-channel backpressure that can stall the agent after many
    tool calls.
    """
    if problem := await sign_in.check_signed_in():
        await cl.Message(content=problem, author="System").send()
        return

    agent = cl.user_session.get("agent")
    if agent is None:
        await cl.Message(
            content="No agent initialised. Check your provider settings.",
            author="System",
        ).send()
        return

    prompt = with_hand_edits(await _collect_uploads(message), session_results())

    # Get message history for multi-turn context.
    # Trim old tool results to free context for the model.
    msg_history = _trim_history(cl.user_session.get("pydantic_history") or [])

    # The @cl.on_message decorator wraps this handler in an "on_message" Step
    # via local_steps. All Steps must be children of that wrapper so they render
    # in chronological order (Steps first, response text last).
    _parent_steps = local_steps.get() or []
    _run_step_id = _parent_steps[-1].id if _parent_steps else None
    # Stash for the sampling-callback wrapper so its Step lives under the
    # same run timeline as the tool steps (rather than as a root-level Step
    # at the bottom of the chat).
    cl.user_session.set("run_step_id", _run_step_id)

    chart_elements: list = []
    fallback_images: list = []
    dashboard_elements: list = []
    needs_reconnect = False
    # Set when a server acting as the user needs a new sign-in: the turn stops.
    sign_in_again_msg: str | None = None
    # AI Act Art. 50(2): one provenance record per turn, shared by every
    # output channel so the same payload always marks identically (the
    # download dedup below compares marked bytes).
    provenance = provenance_record(_current_model_label())
    response_msg = cl.Message(content="")
    response_sent = False
    tool_steps: dict[str, cl.Step] = {}  # tool_call_id → Step
    skills_used: list[str] = []  # loaded this turn, shown under the answer
    result_messages = None

    history_chars = sum(len(str(m)) for m in msg_history)
    logger.info(
        "Message received (%d history messages, ~%dk chars): %.100s",
        len(msg_history),
        history_chars // 1000,
        message.content,
    )
    # Log history structure for debugging context issues
    if msg_history:
        for i, m in enumerate(msg_history):
            parts_info = []
            for p in getattr(m, "parts", []):
                kind = type(p).__name__
                content = getattr(p, "content", "")
                content_len = len(str(content)) if content else 0
                tool = getattr(p, "tool_name", "")
                if tool:
                    parts_info.append(f"{kind}({tool},{content_len}c)")
                else:
                    parts_info.append(f"{kind}({content_len}c)")
            logger.info("  history[%d] %s: %s", i, type(m).__name__, " | ".join(parts_info))

    try:
        text_parts: list[str] = []
        thinking_step: cl.Step | None = None

        async with agent.iter(
            prompt,
            message_history=msg_history or None,
        ) as agent_run:
            async for node in agent_run:
                node_name = type(node).__name__
                logger.debug("Agent node: %s", node_name)

                # ── Model request: collect text ────────────────────
                if Agent.is_model_request_node(node):
                    logger.info("Streaming model request …")
                    # Show a thinking indicator while the model generates
                    thinking_step = cl.Step(name="Thinking", type="run", parent_id=_run_step_id)
                    await thinking_step.send()
                    async with node.stream(agent_run.ctx) as stream:  # type: ignore[var-annotated]
                        async for event in stream:
                            if isinstance(event, PartStartEvent) and isinstance(
                                event.part, TextPart
                            ):
                                if thinking_step:
                                    thinking_step.output = ""
                                    await thinking_step.update()
                                    thinking_step = None
                                # A text after a tool call is a paragraph of its
                                # own, not the tail of the last ("…links.No results").
                                if any(text_parts):
                                    text_parts.append("\n\n")
                                if event.part.content:
                                    text_parts.append(event.part.content)
                            elif isinstance(event, PartDeltaEvent) and isinstance(
                                event.delta, TextPartDelta
                            ):
                                if thinking_step:
                                    thinking_step.output = ""
                                    await thinking_step.update()
                                    thinking_step = None
                                chunk = event.delta.content_delta
                                # Filter leaked model thinking tokens (e.g. Gemma)
                                if "<|channel>" in chunk or "<channel|>" in chunk:
                                    continue
                                text_parts.append(chunk)
                    # Close thinking step if model produced no text (only tool calls)
                    if thinking_step:
                        thinking_step.output = ""
                        await thinking_step.update()
                        thinking_step = None
                    logger.info("Model request complete.")

                # ── Tool calls: show as Chainlit steps ──────────────
                elif Agent.is_call_tools_node(node):
                    logger.info("Processing tool calls …")
                    try:
                        async with (
                            asyncio.timeout(TOOL_CALL_TIMEOUT),
                            node.stream(agent_run.ctx) as stream,
                        ):
                            async for event in stream:
                                if isinstance(event, FunctionToolCallEvent):
                                    tool_name = event.part.tool_name
                                    tool_args = event.part.args
                                    call_id = event.part.tool_call_id
                                    if isinstance(tool_args, str):
                                        try:
                                            tool_args = json.loads(tool_args)
                                        except (json.JSONDecodeError, TypeError):
                                            pass

                                    logger.info(
                                        "Tool call [%s]: %s(%s)", call_id, tool_name, tool_args
                                    )
                                    if isinstance(tool_args, dict):
                                        for k, v in tool_args.items():
                                            vlen = len(str(v)) if v else 0
                                            logger.info(
                                                "  arg %s: %s (%d chars)", k, type(v).__name__, vlen
                                            )
                                    if tool_name == "load_model" and not tool_args:
                                        logger.warning(
                                            "load_model called with EMPTY args — model failed to compose YAML"
                                        )

                                    step = cl.Step(
                                        name=_tool_step_name(tool_name, tool_args),
                                        type="tool",
                                        parent_id=_run_step_id,
                                    )
                                    step.input = (
                                        json.dumps(tool_args, indent=2)
                                        if isinstance(tool_args, dict)
                                        else str(tool_args)
                                    )
                                    await step.send()
                                    tool_steps[call_id] = step
                                    # Sampling that fires while this tool is in flight should
                                    # nest under it (the server triggers sampling from inside
                                    # tool execution).
                                    cl.user_session.set("active_tool_step_id", step.id)

                                elif isinstance(event, FunctionToolResultEvent):
                                    tool_result = _tool_result_fields(event)
                                    result_text = tool_result.text
                                    loaded = _loaded_skill(tool_result)
                                    if loaded:
                                        skills_used.append(loaded)
                                    result_binaries = tool_result.binaries
                                    result_content = tool_result.content
                                    call_id = tool_result.call_id
                                    logger.info(
                                        "Tool result [%s] (%d chars): %s → %s",
                                        call_id,
                                        len(result_content),
                                        tool_result.tool_name,
                                        result_content[:200],
                                    )

                                    again_msg = _sign_in_again(
                                        tool_result, _tool_server(tool_result.tool_name)
                                    )
                                    if again_msg is not None:
                                        # Retrying cannot help, and neither can the
                                        # model: only the IdP's sign-in page can.
                                        logger.warning(
                                            "Tool %s needs the user to sign in again",
                                            tool_result.tool_name,
                                        )
                                        step = tool_steps.pop(call_id, None)  # type: ignore[arg-type]
                                        if step:
                                            step.output = result_content
                                            await step.update()
                                        for s in tool_steps.values():
                                            s.output = "Cancelled (sign in again)"
                                            await s.update()
                                        tool_steps.clear()
                                        cl.user_session.set("active_tool_step_id", None)
                                        sign_in_again_msg = again_msg
                                        raise _SignInAgainError

                                    if _signals_session_loss(tool_result):
                                        logger.warning(
                                            "MCP session error detected in tool result — will reconnect: %s",
                                            result_content[:200],
                                        )
                                        step = tool_steps.pop(call_id, None)  # type: ignore[arg-type]
                                        if step:
                                            step.output = result_content
                                            await step.update()
                                        for cid, s in list(tool_steps.items()):
                                            s.output = "Cancelled (session lost)"
                                            await s.update()
                                        tool_steps.clear()
                                        needs_reconnect = True
                                        break

                                    step = tool_steps.pop(call_id, None)  # type: ignore[arg-type]
                                    cl.user_session.set("active_tool_step_id", None)
                                    if step:
                                        display_text = result_text or (
                                            "(image)" if result_binaries else ""
                                        )
                                        if len(display_text) > STEP_OUTPUT_LIMIT:
                                            step.output = (
                                                display_text[:STEP_OUTPUT_LIMIT]
                                                + f"\n\n… (truncated — {len(display_text):,} chars total)"
                                            )
                                        else:
                                            step.output = display_text
                                        await step.update()

                                    for binary in result_binaries:
                                        if binary.is_image:
                                            fallback_images.append(
                                                cl.Image(
                                                    name="chart",
                                                    content=mark_png(binary.data, provenance),
                                                    display="inline",
                                                    mime=binary.media_type,
                                                )
                                            )

                                    card = await _show_dashboard(tool_result, provenance)
                                    if card is not None:
                                        dashboard_elements.append(card)
                    except _SignInAgainError:
                        logger.info("Tool calls stopped for a new sign-in.")
                    except TimeoutError:
                        logger.warning("Tool call timed out after %ds", TOOL_CALL_TIMEOUT)
                        for call_id, step in list(tool_steps.items()):
                            step.output = "Timed out"
                            await step.update()
                        tool_steps.clear()
                        # A tool slow to unwind from the stop can run into the
                        # timeout; reconnecting would run the turn again.
                        needs_reconnect = sign_in_again_msg is None
                        break
                    except Exception as tool_err:
                        logger.warning("Tool execution error: %s", tool_err)
                        for call_id, step in list(tool_steps.items()):
                            step.output = f"Error: {tool_err}"
                            await step.update()
                        tool_steps.clear()

                        if problem := sign_in.problem_from(tool_err):
                            # The sign-in ended mid-turn. Reconnecting would only
                            # be refused again; the user has to sign in again.
                            text_parts.append(f"\n\n{problem}")
                        elif _is_mcp_session_error(tool_err):
                            needs_reconnect = True
                        else:
                            text_parts.append(f"\n\nTool error: {tool_err}")
                        break
                    logger.info("Tool calls complete.")

                if needs_reconnect or sign_in_again_msg is not None:
                    break

            # Capture full message history while the run context is still open.
            # Even when the run didn't complete (tool error → break), preserve
            # the partial history so the model retains context on the next turn.
            try:
                result_messages = agent_run.all_messages()
                if agent_run.result is not None:
                    logger.info(
                        "Agent run finished — %d messages in history.", len(result_messages)
                    )
                else:
                    logger.info(
                        "Agent run incomplete — preserving %d messages in history.",
                        len(result_messages),
                    )
            except Exception:
                logger.warning("Agent run ended without recoverable history.")

        logger.info(
            "Agent context closed. needs_reconnect=%s, _retried=%s", needs_reconnect, _retried
        )

        if sign_in_again_msg is not None:
            text_parts.append(f"\n\n{sign_in_again_msg}")

        if needs_reconnect:
            logger.info("Triggering full MCP reconnection …")
            reconnected = await _full_reconnect_mcp()
            logger.info("Reconnection result: %s", reconnected)
            if reconnected and not _retried:
                logger.info("Retrying user message after reconnection …")
                await on_message(message, _retried=True)
                return

        # ── Chart rendering (before response) ──────────────────
        # Not for a turn stopped for a new sign-in: a chart no server renders
        # reads as a stale session, which reconnects and runs the turn again.
        if result_messages and not needs_reconnect and sign_in_again_msg is None:
            current_agent = cl.user_session.get("agent") or agent
            mcp_servers = [s for s in current_agent.toolsets if hasattr(s, "read_resource")]
            logger.info(
                "Chart scan: %d messages, %d MCP servers with read_resource",
                len(result_messages),
                len(mcp_servers),
            )
            for msg in result_messages:
                for part in getattr(msg, "parts", []):
                    if type(part).__name__ == "ToolReturnPart":
                        raw = getattr(part, "content", "")
                        content, _ = _split_tool_content(raw)
                        logger.info(
                            "ToolReturnPart [%s] (%d chars): %.200s",
                            getattr(part, "tool_name", "?"),
                            len(content),
                            content[:200],
                        )
                        if UI_URI_PATTERN.search(content):
                            for server in mcp_servers:
                                chart_el = await render_chart_if_present(
                                    content, server, provenance
                                )
                                if chart_el:
                                    chart_elements.append(chart_el)
                                    break
                            else:
                                # All servers failed — likely stale session
                                if not _retried:
                                    logger.warning(
                                        "Chart rendering failed on all servers — reconnecting and retrying"
                                    )
                                    if await _reconnect_mcp():
                                        await on_message(message, _retried=True)
                                        return

        if not chart_elements and fallback_images:
            chart_elements = fallback_images

        # Send the response message AFTER all steps so it appears below them
        response_msg.content = "".join(text_parts)
        if skills_used:
            # UI only: the history the model sees comes from the agent run.
            response_msg.content += "\n\n" + _skills_used_line(skills_used)

        # Attach downloadable files from code blocks in the response
        download_elements = extract_downloads_from_response(response_msg.content, provenance)
        if result_messages:
            download_elements.extend(
                extract_downloads_from_tool_results(result_messages, provenance)
            )
        if download_elements:
            # Deduplicate by content (code block and tool result may overlap)
            seen_content: set[bytes] = set()
            unique: list[Any] = []
            for el in download_elements:
                key = el.content if isinstance(el.content, bytes) else (el.content or "").encode()
                if key not in seen_content:
                    seen_content.add(key)
                    unique.append(el)
            response_msg.elements = unique

        await response_msg.send()
        response_sent = True
        logger.debug("Response message sent.")

        # Save message history for next turn — skip when the run was
        # interrupted by a session error to avoid persisting incomplete
        # tool calls that would block the next turn.
        # Nor when it stopped for a new sign-in: its tool calls have no results.
        if result_messages is not None and not needs_reconnect and sign_in_again_msg is None:
            cl.user_session.set("pydantic_history", result_messages)

        if chart_elements or dashboard_elements:
            logger.info(
                "Sending %d chart and %d dashboard elements",
                len(chart_elements),
                len(dashboard_elements),
            )
            await cl.Message(
                content="",
                elements=[*chart_elements, *dashboard_elements],
            ).send()

        # ── Mermaid diagram rendering ──────────────────────────────
        # If tool results contain Mermaid syntax and the LLM response
        # doesn't already include a mermaid code block, send it so
        # the client-side Mermaid.js renderer picks it up.
        if result_messages and "```mermaid" not in response_msg.content:
            for diagram in extract_mermaid_from_tool_results(result_messages):
                logger.info("Sending Mermaid diagram (%d chars)", len(diagram))
                await cl.Message(content=f"```mermaid\n{diagram}\n```").send()

    except BaseException as e:
        # BaseException catches asyncio.CancelledError (Python 3.9+)
        # which Chainlit may raise on WebSocket disconnect / timeout.
        if isinstance(e, KeyboardInterrupt | SystemExit):
            raise

        sign_in_msg = sign_in.problem_from(e)
        provider_msg = _format_provider_error(e)

        if sign_in_msg is not None:
            logger.warning("Message stopped by the sign-in: %s", sign_in_msg)
        elif provider_msg is not None:
            # Expected provider failure (402, 429, stream-level error) — short log, no traceback.
            logger.warning("Provider error: %s", str(e).strip() or type(e).__name__)
        else:
            logger.exception("Error in message handler")

        try:
            if sign_in_msg is not None:
                await cl.Message(content=sign_in_msg, author="System").send()
            elif provider_msg is None and _is_mcp_session_error(e):
                if await _reconnect_mcp() and not _retried:
                    await on_message(message, _retried=True)
                    return
            else:
                content = provider_msg if provider_msg else f"Error: {e}"
                # Store the augmented prompt: the retry re-sends text only, so
                # the upload notice has to survive in the content itself.
                cl.user_session.set("retry_content", prompt)
                await cl.Message(
                    content=content,
                    author="System",
                    actions=[cl.Action(name="retry_message", payload={}, label="Retry")],
                ).send()
        except Exception:
            pass  # UI may already be gone
    finally:
        # Ensure the response message is sent even on error so the UI
        # never shows a permanent "loading" state.
        try:
            if not response_sent:
                response_msg.content = "".join(text_parts) if text_parts else ""
                await response_msg.send()
        except Exception:
            pass
