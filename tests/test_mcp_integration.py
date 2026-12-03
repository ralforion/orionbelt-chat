# SPDX-FileCopyrightText: RALFORION d.o.o.
#
# SPDX-License-Identifier: BUSL-1.1

"""End-to-end coverage of the tool-call → tool-result path.

Layer 1 (``test_tool_results.py``) pins the extraction in isolation. This layer
drives the real thing: a genuine MCP server subprocess over stdio, a genuine
Pydantic AI agent run, and the same ``is_call_tools_node`` → ``node.stream``
loop the app uses — so a change in how Pydantic AI emits tool events fails here
even if the event shape itself is unchanged.

No API key and no network: ``FunctionModel`` scripts the LLM side, so the only
subprocess is the fake MCP server in ``fake_mcp_server.py``.
"""

import asyncio
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from pydantic_ai import Agent
from pydantic_ai.mcp import MCPToolset, StdioTransport
from pydantic_ai.messages import (
    FunctionToolCallEvent,
    FunctionToolResultEvent,
    ModelMessage,
    ModelRequest,
    ModelResponse,
    RetryPromptPart,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel
from pydantic_ai.toolsets import FunctionToolset

from orionbelt_chat.app import _MCP_ERROR_PHRASES, _tool_result_fields

SERVER = Path(__file__).parent / "fake_mcp_server.py"

# Spawning a Python subprocess and completing the MCP handshake is the slow
# part; keep it well clear of the app's own timeouts on a loaded CI runner.
TIMEOUT = 60


def _toolset() -> MCPToolset:
    return MCPToolset(
        StdioTransport(command=sys.executable, args=[str(SERVER)]),
        read_timeout=TIMEOUT,
    )


def _script_one_call(tool_name: str, args: dict):
    """A model that calls `tool_name` once, then answers with plain text."""

    def model_fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        called = any(
            isinstance(part, ToolCallPart)
            for message in messages
            if isinstance(message, ModelResponse)
            for part in message.parts
        )
        if called:
            return ModelResponse(parts=[TextPart("done")])
        return ModelResponse(parts=[ToolCallPart(tool_name=tool_name, args=args)])

    return FunctionModel(model_fn)


async def _run_and_collect(tool_name: str, args: dict) -> list[FunctionToolResultEvent]:
    """Drive one agent turn, mirroring the app's node/event loop."""
    toolset = _toolset()
    agent = Agent(model=_script_one_call(tool_name, args), toolsets=[toolset])

    results: list[FunctionToolResultEvent] = []
    async with agent:
        async with agent.iter("go") as agent_run:
            async for node in agent_run:
                if Agent.is_call_tools_node(node):
                    async with node.stream(agent_run.ctx) as stream:
                        async for event in stream:
                            if isinstance(event, FunctionToolResultEvent):
                                results.append(event)
    return results


class TestRealToolResults:
    """The fake server really runs, so these exercise the whole path."""

    async def test_text_result(self):
        (event,) = await _run_and_collect("echo", {"text": "hello from mcp"})
        result = _tool_result_fields(event)
        assert result.tool_name == "echo"
        assert result.call_id
        assert "hello from mcp" in result.text
        assert not result.is_error

    async def test_a_tool_error_asking_to_sign_in_again_is_recognised(self):
        """A server's ToolError reaches the app as an error result carrying its code."""
        from orionbelt_chat import sign_in

        event, *_retries = await _run_and_collect("warehouse_query", {})
        result = _tool_result_fields(event)
        assert result.is_error
        assert sign_in.sign_in_again_from(result.text, is_error=True) == sign_in.SignInAgain()

    async def test_structured_result(self):
        (event,) = await _run_and_collect("row_count", {"table": "orders"})
        result = _tool_result_fields(event)
        assert "orders" in result.text
        assert "42" in result.text

    async def test_binary_result_is_split_out(self):
        # The case that motivated `content` falling back to str(part.content):
        # an image-only result must still yield something displayable.
        (event,) = await _run_and_collect("render_chart", {})
        result = _tool_result_fields(event)
        assert result.binaries, "expected the PNG to be split out as binary content"
        assert result.binaries[0].media_type == "image/png"
        assert result.content != ""

    async def test_upstream_error_trips_the_reconnect_check(self):
        (event,) = await _run_and_collect("flaky", {})
        result = _tool_result_fields(event)
        assert any(phrase in result.content for phrase in _MCP_ERROR_PHRASES)


class TestEventOrdering:
    """The handler assumes a call event precedes its result, keyed by call id."""

    async def test_call_and_result_share_a_call_id(self):
        toolset = _toolset()
        agent = Agent(
            model=_script_one_call("echo", {"text": "x"}),
            toolsets=[toolset],
        )

        calls: list[str] = []
        results: list[str] = []
        async with agent:
            async with agent.iter("go") as agent_run:
                async for node in agent_run:
                    if Agent.is_call_tools_node(node):
                        async with node.stream(agent_run.ctx) as stream:
                            async for event in stream:
                                if isinstance(event, FunctionToolCallEvent):
                                    calls.append(event.part.tool_call_id)
                                elif isinstance(event, FunctionToolResultEvent):
                                    results.append(_tool_result_fields(event).call_id)

        assert calls and calls == results, (
            "tool_steps is keyed by call id — a mismatch orphans the step in the UI"
        )


class TestConfiguredServer:
    """The feature a user actually wants: a server the app did not ship with.

    Goes through the real config path — a YAML file, `get_mcp_servers_named()`,
    the transport factory — rather than constructing a toolset directly, so it
    covers the wiring an end user depends on.
    """

    @staticmethod
    def _config(tmp_path, extra=""):
        path = tmp_path / "mcp_servers.yaml"
        path.write_text(
            "servers:\n"
            "  - name: My Own Server\n"
            f"    command: {sys.executable}\n"
            f'    args: ["{SERVER}"]\n' + extra,
            encoding="utf-8",
        )
        return path

    def test_third_party_server_is_configurable(self, tmp_path, monkeypatch):
        from orionbelt_chat import mcp_config
        from orionbelt_chat.mcp_servers import get_mcp_servers_named

        monkeypatch.setattr(mcp_config, "config_path", lambda: self._config(tmp_path))
        names = [name for name, _ in get_mcp_servers_named()]
        assert "My Own Server" in names

    async def test_configured_server_answers_a_tool_call(self, tmp_path, monkeypatch):
        from orionbelt_chat import mcp_config
        from orionbelt_chat.mcp_servers import get_mcp_servers_named

        monkeypatch.setattr(mcp_config, "config_path", lambda: self._config(tmp_path))
        toolset = dict(get_mcp_servers_named())["My Own Server"]

        agent = Agent(model=_script_one_call("echo", {"text": "configured!"}), toolsets=[toolset])
        results = []
        async with agent:
            async with agent.iter("go") as agent_run:
                async for node in agent_run:
                    if Agent.is_call_tools_node(node):
                        async with node.stream(agent_run.ctx) as stream:
                            async for event in stream:
                                if isinstance(event, FunctionToolResultEvent):
                                    results.append(_tool_result_fields(event))

        assert results, "the configured server produced no tool result"
        assert "configured!" in results[0].text

    def test_sampling_flag_is_honoured(self, tmp_path, monkeypatch):
        from orionbelt_chat import mcp_config
        from orionbelt_chat.mcp_servers import servers_using_sampling

        monkeypatch.setattr(
            mcp_config, "config_path", lambda: self._config(tmp_path, "    sampling: true\n")
        )
        assert "My Own Server" in servers_using_sampling()


def _script_calls(*calls: tuple[str, dict]):
    """A model that makes *calls* one per turn, then answers; records its instructions."""
    seen: list[str | None] = []

    def model_fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        seen.append(info.instructions)
        made = sum(
            isinstance(part, ToolCallPart)
            for message in messages
            if isinstance(message, ModelResponse)
            for part in message.parts
        )
        if made < len(calls):
            tool_name, args = calls[made]
            return ModelResponse(parts=[ToolCallPart(tool_name=tool_name, args=args)])
        return ModelResponse(parts=[TextPart("done")])

    return FunctionModel(model_fn), seen


async def _skill_results(toolset: MCPToolset, *calls: tuple[str, dict]) -> list[str]:
    """Discover the fake server's skills, then run *calls* against them; the result texts."""
    from orionbelt_chat.skills import discover_server_skills, skills_toolset

    found, _ = await discover_server_skills("Fake", toolset)
    model, _seen = _script_calls(*calls)
    agent = Agent(model=model, toolsets=[toolset, skills_toolset(found)])
    texts: list[str] = []
    async with agent.iter("go") as agent_run:
        async for node in agent_run:
            if Agent.is_call_tools_node(node):
                async with node.stream(agent_run.ctx) as stream:
                    async for event in stream:
                        if isinstance(event, FunctionToolResultEvent):
                            texts.append(_tool_result_fields(event).text)
    return texts


class TestServerSkills:
    """Skills a server publishes as `skill://` resources, read over a real session."""

    async def test_discovers_the_published_skills_only(self):
        from orionbelt_chat.skills import discover_server_skills

        async with _toolset() as toolset:
            found, errors = await discover_server_skills("Fake", toolset)
        assert [s.name for s in found] == ["fake-skill", "folded-skill"]
        assert all(s.server_name == "Fake" for s in found)
        assert errors == []

    async def test_a_folded_description_is_read_from_the_file(self):
        # FastMCP before 4 lists `description: >-` as ">-"; the catalog needs the text.
        from orionbelt_chat.skills import discover_server_skills

        async with _toolset() as toolset:
            found, _ = await discover_server_skills("Fake", toolset)
        folded = next(s for s in found if s.name == "folded-skill")
        assert folded.description == "Folded description over two lines."

    async def test_load_skill_and_a_reference_over_mcp(self):
        from orionbelt_chat.skills import LOAD_SKILL_TOOL, READ_SKILL_FILE_TOOL

        async with _toolset() as toolset:
            loaded, reference = await _skill_results(
                toolset,
                (LOAD_SKILL_TOOL, {"name": "fake-skill"}),
                (READ_SKILL_FILE_TOOL, {"name": "fake-skill", "path": "references/guide.md"}),
            )
        assert loaded.startswith('<skill name="fake-skill">\n# Fake skill')
        assert "description:" not in loaded
        # Listed from the manifest, without SKILL.md itself.
        assert loaded.endswith("- references/guide.md")
        assert reference == "Guide: use row_count."

    async def test_a_skill_uri_from_server_instructions_is_understood(self):
        from orionbelt_chat.skills import LOAD_SKILL_TOOL, READ_SKILL_FILE_TOOL

        async with _toolset() as toolset:
            loaded, reference = await _skill_results(
                toolset,
                (LOAD_SKILL_TOOL, {"name": "skill://fake-skill/SKILL.md"}),
                (
                    READ_SKILL_FILE_TOOL,
                    {"name": "fake-skill", "path": "skill://fake-skill/references/guide.md"},
                ),
            )
        assert loaded.startswith('<skill name="fake-skill">')
        assert reference == "Guide: use row_count."

    async def test_a_missing_file_is_an_answer_not_a_failed_run(self):
        from orionbelt_chat.skills import READ_SKILL_FILE_TOOL

        async with _toolset() as toolset:
            (text,) = await _skill_results(
                toolset, (READ_SKILL_FILE_TOOL, {"name": "fake-skill", "path": "references/x.md"})
            )
        assert text.startswith("Error: could not read skill://fake-skill/references/x.md")

    async def test_climbing_out_is_refused_before_the_server_is_asked(self):
        from orionbelt_chat.skills import READ_SKILL_FILE_TOOL

        async with _toolset() as toolset:
            (text,) = await _skill_results(
                toolset, (READ_SKILL_FILE_TOOL, {"name": "fake-skill", "path": "../other/SKILL.md"})
            )
        assert "outside the skill 'fake-skill'" in text


class TestServerInstructions:
    """What a server sends at initialization, passed on to the model by name."""

    async def test_reaches_the_model_under_the_server_name(self, monkeypatch):
        from orionbelt_chat import agent as agent_module
        from orionbelt_chat import mcp_servers

        monkeypatch.setattr(mcp_servers, "servers_with_instructions", lambda: frozenset({"Fake"}))
        model, seen = _script_calls()
        monkeypatch.setattr(agent_module, "resolve_model", lambda provider, name: model)

        async with _toolset() as toolset:
            forwarded = mcp_servers.server_instructions([("Fake", toolset)])
            agent = agent_module.make_agent(
                "openrouter", "any", toolsets=[toolset], server_instructions=forwarded
            )
            await agent.run("go")

        assert forwarded == [("Fake", "Fake server instructions: call echo before row_count.")]
        assert seen and "### Fake\n\nFake server instructions" in (seen[0] or "")

    async def test_a_server_that_was_never_entered_has_none(self, monkeypatch):
        from orionbelt_chat import mcp_servers

        monkeypatch.setattr(mcp_servers, "servers_with_instructions", lambda: frozenset({"Fake"}))
        assert mcp_servers.server_instructions([("Fake", _toolset())]) == []


class TestServerOptOuts:
    """`skills: false` and `instructions: false` in mcp_servers.yaml."""

    def test_both_default_on_and_can_be_switched_off(self, tmp_path, monkeypatch):
        from orionbelt_chat import mcp_config, mcp_servers

        config = TestConfiguredServer._config(
            tmp_path,
            "  - name: Quiet Server\n"
            f"    command: {sys.executable}\n"
            f'    args: ["{SERVER}"]\n'
            "    skills: false\n"
            "    instructions: 'no'\n",
        )
        monkeypatch.setattr(mcp_config, "config_path", lambda: config)
        assert "My Own Server" in mcp_servers.servers_with_skills()
        assert "My Own Server" in mcp_servers.servers_with_instructions()
        assert "Quiet Server" not in mcp_servers.servers_with_skills()
        assert "Quiet Server" not in mcp_servers.servers_with_instructions()

    async def test_switched_off_instructions_are_not_read(self, tmp_path, monkeypatch):
        from orionbelt_chat import mcp_config, mcp_servers

        config = TestConfiguredServer._config(tmp_path, "    instructions: false\n")
        monkeypatch.setattr(mcp_config, "config_path", lambda: config)
        async with _toolset() as toolset:
            assert mcp_servers.server_instructions([("My Own Server", toolset)]) == []


class TestSignInAgainInTheTurn:
    """The app stops a turn for a new sign-in only for a server acting as the user."""

    @staticmethod
    def _error(text: str):
        from orionbelt_chat.app import ToolResult

        return ToolResult(
            call_id="c1",
            tool_name="warehouse_query",
            text=text,
            binaries=[],
            content=text,
            is_error=True,
        )

    def test_a_server_acting_as_the_user_gets_the_message(self):
        from unittest.mock import patch

        from orionbelt_chat import app

        result = self._error("[DATA_SOURCE_SIGN_IN_INTERACTION_REQUIRED] sign in again")
        with (
            patch.object(app, "servers_acting_as_user", return_value=frozenset({"OBA"})),
            patch.object(app.sign_in, "sign_in_again_message", return_value="msg") as message,
        ):
            assert app._sign_in_again(result, "OBA") == "msg"
            assert message.call_args.args[0] == "OBA"
            # The same answer from a server with its own credential: not ours to fix.
            assert app._sign_in_again(result, "Other") is None
            assert app._sign_in_again(result, None) is None

    def test_the_tools_server_is_found_by_name(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        from orionbelt_chat import app

        listing = {
            "OBA": [SimpleNamespace(name="warehouse_query")],
            "Down": None,
            "OBSL": [SimpleNamespace(name="list_models")],
        }
        with patch.object(app.cl, "user_session") as user_session:
            user_session.get.return_value = listing
            assert app._tool_server("warehouse_query") == "OBA"
            assert app._tool_server("list_models") == "OBSL"
            assert app._tool_server("missing") is None


class TestSignInAgainEndsTheTurn:
    """Through the real `on_message`: the turn ends at the answer asking for a sign-in.

    `warehouse_query` on the fake stdio server answers the way OrionBelt Analytics
    does; a local tool can be in flight beside it, and a chart can sit in the
    history. Nothing may carry the turn on: no reconnect, no second model request.
    """

    SIGN_IN_AGAIN = "**Warehouse** needs you to sign in again"

    @staticmethod
    def _model(*tools: str) -> tuple[FunctionModel, list]:
        """Calls every tool in one response, then answers; and the requests it got."""
        requests: list = []

        async def stream_fn(messages: list[ModelMessage], info: AgentInfo):
            requests.append(messages)
            last = messages[-1]
            if any(isinstance(p, ToolReturnPart | RetryPromptPart) for p in last.parts):
                yield "the model saw the error"
            else:
                yield {i: DeltaToolCall(name=t, json_args="{}") for i, t in enumerate(tools)}

        return FunctionModel(stream_function=stream_fn), requests

    async def _turn(self, agent: Agent, *, history: list | None = None, timeout: float = 30):
        sent: list = []

        class FakeMessage:
            def __init__(self, content="", elements=None, **_kwargs):
                self.content = content
                self.elements = elements or []

            async def send(self):
                sent.append(self)
                return self

        class FakeStep:
            def __init__(self, name="", **_kwargs):
                self.name, self.id = name, f"step-{name}"
                self.input = self.output = ""

            async def send(self):
                return self

            async def update(self):
                return self

        store: dict = {
            "agent": agent,
            "provider": "openrouter",
            "model": "m",
            "pydantic_history": history or [],
            "mcp_tools": {
                "Warehouse": [SimpleNamespace(name="warehouse_query")],
                "Local": [SimpleNamespace(name="slow_lookup")],
            },
        }
        mocks = SimpleNamespace(
            full_reconnect=AsyncMock(return_value=True),
            reconnect=AsyncMock(return_value=True),
            render_chart=AsyncMock(return_value=None),
        )
        from orionbelt_chat import app

        with (
            patch.object(app.cl, "user_session") as user_session,
            patch.object(app.cl, "Message", FakeMessage),
            patch.object(app.cl, "Step", FakeStep),
            patch.object(app, "local_steps", SimpleNamespace(get=lambda: [])),
            patch.object(app, "_collect_uploads", AsyncMock(return_value="go")),
            patch.object(app, "_full_reconnect_mcp", mocks.full_reconnect),
            patch.object(app, "_reconnect_mcp", mocks.reconnect),
            patch.object(app, "render_chart_if_present", mocks.render_chart),
            patch.object(app, "servers_acting_as_user", return_value=frozenset({"Warehouse"})),
            patch.object(app.sign_in, "sign_in_again_message", return_value=self.SIGN_IN_AGAIN),
            patch.object(app, "TOOL_CALL_TIMEOUT", timeout),
        ):
            user_session.set.side_effect = store.__setitem__
            user_session.get.side_effect = lambda k, d=None: store.get(k, d)
            await asyncio.wait_for(app.on_message(SimpleNamespace(content="go")), TIMEOUT)
        mocks.answers = [m.content for m in sent]
        mocks.history = store["pydantic_history"]
        return mocks

    def _assert_ended_here(self, turn, requests) -> None:
        assert len(requests) == 1, "the model must not be asked again"
        turn.full_reconnect.assert_not_awaited()
        turn.reconnect.assert_not_awaited()
        assert any(self.SIGN_IN_AGAIN in a for a in turn.answers)
        assert not any("the model saw the error" in a for a in turn.answers)

    async def test_a_tool_still_running_is_cancelled_not_waited_for(self):
        cancelled = asyncio.Event()

        async def slow_lookup() -> str:
            """Take far longer than the turn may wait."""
            try:
                await asyncio.sleep(3600)
            except asyncio.CancelledError:
                cancelled.set()
                raise
            return "late"

        model, requests = self._model("warehouse_query", "slow_lookup")
        agent = Agent(model=model, toolsets=[_toolset(), FunctionToolset([slow_lookup])])
        started = time.monotonic()
        turn = await self._turn(agent, timeout=10)

        # Left running, it would hold the turn until the tool-call timeout,
        # which reconnects and asks the model again.
        assert time.monotonic() - started < 10
        assert cancelled.is_set()
        self._assert_ended_here(turn, requests)
        assert turn.history == [], "a turn stopped mid-call is not kept"

    async def test_a_server_tool_still_running_is_not_waited_for(self):
        model, requests = self._model("warehouse_query", "slow_query")
        started = time.monotonic()
        turn = await self._turn(Agent(model=model, toolsets=[_toolset()]), timeout=10)

        assert time.monotonic() - started < 10
        self._assert_ended_here(turn, requests)

    async def test_a_timeout_while_a_tool_unwinds_does_not_retry_the_turn(self):
        async def slow_lookup() -> str:
            """Outlast the tool-call timeout even while being cancelled."""
            try:
                await asyncio.sleep(3600)
            except asyncio.CancelledError:
                await asyncio.sleep(3)
                raise
            return "late"

        model, requests = self._model("warehouse_query", "slow_lookup")
        agent = Agent(model=model, toolsets=[_toolset(), FunctionToolset([slow_lookup])])
        turn = await self._turn(agent, timeout=1.5)

        self._assert_ended_here(turn, requests)

    async def test_a_chart_in_the_history_is_not_recovered(self):
        # Every server failing to render a chart reads as a stale session: the
        # app reconnects and runs the message again. Not for a turn that stopped.
        history = [
            ModelRequest(parts=[UserPromptPart("chart please")]),
            ModelResponse(parts=[ToolCallPart("render_chart", {}, tool_call_id="old")]),
            ModelRequest(
                parts=[ToolReturnPart("render_chart", "ui://charts/old-1", tool_call_id="old")]
            ),
            ModelResponse(parts=[TextPart("Here it is.")]),
        ]
        model, requests = self._model("warehouse_query")
        turn = await self._turn(Agent(model=model, toolsets=[_toolset()]), history=history)

        self._assert_ended_here(turn, requests)
        turn.render_chart.assert_not_awaited()
        assert turn.history == history, "a turn stopped mid-call is not kept"


class TestTheAnswer:
    """Through the real `on_message`: the text the user reads at the end of a turn."""

    async def test_a_text_after_a_tool_call_is_a_new_paragraph(self):
        async def stream_fn(messages: list[ModelMessage], info: AgentInfo):
            if any(isinstance(p, ToolReturnPart) for p in messages[-1].parts):
                yield "It has 42 rows."
            else:
                yield "Let me count them."
                yield {1: DeltaToolCall(name="row_count", json_args='{"table": "orders"}')}

        agent = Agent(model=FunctionModel(stream_function=stream_fn), toolsets=[_toolset()])
        # The sign-in turn's harness: the real `on_message`, the fake server.
        turn = await TestSignInAgainEndsTheTurn()._turn(agent)
        assert "Let me count them.\n\nIt has 42 rows." in turn.answers


class TestDashboards:
    """A query's rows reach a dashboard without passing through the model again.

    The real hook every MCP toolset gets (`mcp_servers.process_tool_call`) keeps
    the fake server's table; the model reads its id off the result and names it
    in `show_dashboard`, whose layout the app turns into the element's props.
    """

    @staticmethod
    async def _dashboard(monkeypatch, query_tool: str, view: dict, query_args: dict | None = None):
        from orionbelt_chat import dashboards, mcp_servers
        from orionbelt_chat.provenance import provenance_record

        store = dashboards.ResultStore()
        monkeypatch.setattr(dashboards, "session_results", lambda: store)
        seen: list = []

        def model_fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            returns = [
                part
                for message in messages
                if isinstance(message, ModelRequest)
                for part in message.parts
                if isinstance(part, ToolReturnPart)
            ]
            if not returns:
                call = ToolCallPart(tool_name=query_tool, args=query_args or {})
                return ModelResponse(parts=[call])
            if len(returns) == 1:
                content = returns[0].content
                # JSON text stays text, so history trimming still applies to it.
                seen.append(json.loads(content) if isinstance(content, str) else content)
                result_id = seen[0][dashboards.RESULT_ID_KEY]
                args = {"title": "T", "views": [{"result_id": result_id, **view}]}
                return ModelResponse(parts=[ToolCallPart(tool_name="show_dashboard", args=args)])
            return ModelResponse(parts=[TextPart("done")])

        toolset = MCPToolset(
            StdioTransport(command=sys.executable, args=[str(SERVER)]),
            read_timeout=TIMEOUT,
            process_tool_call=mcp_servers.process_tool_call,
        )
        agent = Agent(
            model=FunctionModel(model_fn), toolsets=[toolset, dashboards.dashboard_toolset()]
        )
        results = []
        async with agent:
            async with agent.iter("go") as agent_run:
                async for node in agent_run:
                    if Agent.is_call_tools_node(node):
                        async with node.stream(agent_run.ctx) as stream:
                            async for event in stream:
                                if isinstance(event, FunctionToolResultEvent):
                                    results.append(_tool_result_fields(event))

        shown = results[-1]
        assert shown.tool_name == "show_dashboard" and not shown.is_error
        spec = shown.metadata[dashboards.DASHBOARD_SPEC]
        props = dashboards.dashboard_props(spec, store, provenance_record(), "https://cdn")
        return seen[0], props

    async def test_rows_as_objects(self, monkeypatch):
        seen, props = await self._dashboard(
            monkeypatch, "run_sql", {"plugin": "Y Bar", "group_by": ["region"]}
        )
        assert seen["chat_result_id"] == "r1"
        assert seen["data"][0] == {"region": "EU", "revenue": 120.5}
        assert props["tables"]["r1"]["data"] == {"region": ["EU", "US"], "revenue": [120.5, 98.25]}
        assert props["views"][0]["config"] == {"plugin": "Y Bar", "group_by": ["region"]}

    async def test_rows_as_arrays_in_json_text(self, monkeypatch):
        seen, props = await self._dashboard(monkeypatch, "run_semantic_query", {})
        assert isinstance(seen, dict) and seen["rows"][0] == ["Bikes", "39.76"]
        assert seen["chat_result_id"] == "r1"
        table = props["tables"]["r1"]
        assert table["schema"] == {"Category": "string", "Margin": "float"}
        assert table["data"]["Margin"] == [39.76, 14.96]
        # The SQL the result reports, shown on hover under the dashboard.
        assert table["query"] == "SELECT category, margin FROM sales"

    async def test_sparql_triples_as_a_graph(self, monkeypatch):
        from orionbelt_chat import dashboards

        query = "CONSTRUCT { ?s ?p ?o } WHERE { ?s ?p ?o } LIMIT 3"
        seen, props = await self._dashboard(
            monkeypatch, "sparql_query", {"plugin": "Graph"}, {"query": query}
        )
        assert seen["chat_result_id"] == "r1"
        table = props["tables"]["r1"]
        assert table["schema"] == {"subject": "string", "predicate": "string", "object": "string"}
        # Literals as their text, as the graph labels them.
        assert table["data"]["object"] == ["http://example.org/onto#Person", "Person", "2024-05-01"]
        # The query the call ran, there being no SQL in a SPARQL result.
        assert table["query"] == query
        assert props["views"][0]["config"] == {
            "plugin": "Graph",
            "columns": ["subject", "object", "predicate"],
        }
        assert props["network"]["version"] == dashboards.VIS_NETWORK_VERSION
