# SPDX-FileCopyrightText: RALFORION d.o.o.
#
# SPDX-License-Identifier: BUSL-1.1

"""Tests for orionbelt_chat.mcp_servers."""

from unittest.mock import patch

import httpx
import pytest
from pydantic_ai.mcp import StdioTransport, StreamableHttpTransport
from pydantic_ai.models.test import TestModel

from orionbelt_chat.mcp_config import ServerDef
from orionbelt_chat.mcp_servers import _is_url, _make_server, get_mcp_servers_named


class TestIsUrl:
    def test_http(self):
        assert _is_url("http://localhost:8080") is True

    def test_https(self):
        assert _is_url("https://api.example.com/mcp") is True

    def test_local_path(self):
        assert _is_url("/home/user/mcp-server") is False

    def test_relative_path(self):
        assert _is_url("../mcp-server") is False

    def test_empty(self):
        assert _is_url("") is False


def _def(**kwargs) -> ServerDef:
    return ServerDef(name=kwargs.pop("name", "Test Server"), **kwargs)


class TestMakeServer:
    def test_url_creates_streamable_http(self):
        server = _make_server(_def(endpoint="http://localhost:8080/mcp"), None)
        assert isinstance(server.client.transport, StreamableHttpTransport)

    def test_url_passes_headers_to_streamable_http(self):
        server = _make_server(
            _def(endpoint="http://localhost:8080/mcp", headers={"Authorization": "Bearer token"}),
            None,
        )
        transport = server.client.transport
        assert isinstance(transport, StreamableHttpTransport)
        assert transport.headers == {"Authorization": "Bearer token"}

    def test_path_creates_stdio(self):
        server = _make_server(_def(endpoint="/opt/mcp-server", module="my_module"), None)
        assert isinstance(server.client.transport, StdioTransport)

    def test_stdio_runs_module_via_uv(self):
        server = _make_server(_def(endpoint="/opt/mcp-server", module="my_module"), None)
        transport = server.client.transport
        assert transport.command == "uv"
        assert transport.args == [
            "run",
            "--directory",
            "/opt/mcp-server",
            "python",
            "-m",
            "my_module",
        ]


class TestSubprocessEnvironment:
    """A server's `env:` adds to the inherited baseline, it does not replace it.

    The MCP SDK treats a supplied `env` as the subprocess's entire environment,
    so naming one variable used to drop HOME, PATH and the rest of the baseline
    the same server receives when `env:` is absent.
    """

    def test_env_is_layered_over_the_default_inherited_vars(self):
        server = _make_server(
            _def(command="npx", args=["-y", "server-fs"], env={"BRAVE_API_KEY": "k"}), None
        )
        env = server.client.transport.env
        assert env["BRAVE_API_KEY"] == "k"
        assert "PATH" in env

    def test_no_env_leaves_the_sdk_default_in_place(self):
        server = _make_server(_def(command="npx", args=["-y", "server-fs"]), None)
        assert server.client.transport.env is None

    def test_directory_server_gets_the_same_treatment(self):
        server = _make_server(_def(endpoint="/opt/s", module="m", env={"LOG_LEVEL": "debug"}), None)
        env = server.client.transport.env
        assert env["LOG_LEVEL"] == "debug"
        assert "PATH" in env


class TestSamplingToolsCapability:
    """`sampling.tools` must be advertised, else servers reject sampling calls
    carrying tools. Pydantic-AI only ever sets a bare `SamplingCapability()`."""

    def test_advertised_when_sampling_model_present(self):
        server = _make_server(
            _def(endpoint="http://localhost:8080/mcp", sampling=True), TestModel()
        )
        capabilities = server.client._session_kwargs["sampling_capabilities"]
        assert capabilities.tools is not None

    def test_not_advertised_when_sampling_disabled(self):
        server = _make_server(_def(endpoint="http://localhost:8080/mcp"), None)
        session_kwargs = server.client._session_kwargs
        assert session_kwargs.get("sampling_callback") is None
        assert session_kwargs.get("sampling_capabilities") is None


@pytest.fixture
def mock_settings():
    """Patched settings with concrete defaults.

    The timeout must be a real number: FastMCP coerces it to a timedelta at
    construction time, so a bare MagicMock raises TypeError.

    Both modules are patched because the endpoint variables are read in
    `mcp_config` while the timeouts are read in `mcp_servers`; `config_path` is
    stubbed so a stray mcp_servers.yaml in the working directory cannot leak
    into these assertions.
    """
    with (
        patch("orionbelt_chat.mcp_servers.settings") as server_settings,
        patch("orionbelt_chat.mcp_config.settings") as config_settings,
        patch("orionbelt_chat.mcp_config.config_path", return_value=None),
    ):
        server_settings.mcp_request_timeout_seconds = 300
        server_settings.mcp_allow_sampling = False
        config_settings.analytics_server_dir = ""
        config_settings.semantic_layer_server_dir = ""
        config_settings.analytics_server_auth = ""
        config_settings.semantic_layer_server_auth = ""
        config_settings.analytics_server_scope = ""
        config_settings.semantic_layer_server_scope = ""
        config_settings.mcp_servers_file = ""
        config_settings.oidc_issuer = ""
        yield config_settings


class TestGetMcpServersNamed:
    def test_empty_config_returns_empty(self, mock_settings):
        assert get_mcp_servers_named() == []

    def test_one_configured(self, mock_settings):
        mock_settings.analytics_server_dir = "http://localhost:8001/mcp"
        result = get_mcp_servers_named()
        assert len(result) == 1
        name, server = result[0]
        assert name == "OrionBelt Analytics"
        assert isinstance(server.client.transport, StreamableHttpTransport)

    def test_both_configured(self, mock_settings):
        mock_settings.analytics_server_dir = "http://localhost:8001/mcp"
        mock_settings.semantic_layer_server_dir = "/opt/semantic-layer"
        assert len(get_mcp_servers_named()) == 2

    def test_returns_name_server_pairs(self, mock_settings):
        mock_settings.analytics_server_dir = "/opt/analytics"
        mock_settings.semantic_layer_server_dir = "/opt/semantic"
        names = [n for n, _ in get_mcp_servers_named()]
        assert names == ["OrionBelt Analytics", "OrionBelt Semantic Layer"]


class TestSamplingIsPerServer:
    """MCP_ALLOW_SAMPLING is the global switch; `sampling:` is the per-server one.

    Without both, attaching a third-party server would hand it a route back to
    the user's LLM budget purely because sampling was enabled for OrionBelt.
    """

    def test_server_without_the_flag_gets_no_sampling(self):
        server = _make_server(_def(endpoint="https://x/mcp", sampling=False), TestModel())
        kwargs = server.client._session_kwargs
        assert kwargs.get("sampling_callback") is None
        assert kwargs.get("sampling_capabilities") is None

    def test_only_declared_servers_receive_the_model(self):
        defs = [
            ServerDef(name="Quiet", endpoint="https://a/mcp", sampling=False),
            ServerDef(name="Sampler", endpoint="https://b/mcp", sampling=True),
        ]
        with (
            patch("orionbelt_chat.mcp_servers.load_server_defs", return_value=(defs, [])),
            patch("orionbelt_chat.mcp_servers._resolve_sampling_model", return_value=TestModel()),
        ):
            got = {
                name: server.client._session_kwargs.get("sampling_callback") is not None
                for name, server in get_mcp_servers_named()
            }
        assert got == {"Quiet": False, "Sampler": True}


class _UserAuth(httpx.Auth):
    """Stands in for the signed-in user's bearer auth, for one scope."""

    def __init__(self, scope: str | None = None) -> None:
        self.scope = scope


class TestUserAuth:
    """The user's token goes to `auth: user` servers, and to no other."""

    def test_an_auth_user_server_gets_the_users_auth(self):
        server = _make_server(_def(endpoint="https://x/mcp", auth="user"), None, None, _UserAuth)
        auth = server.client.transport.auth
        assert isinstance(auth, _UserAuth)
        assert auth.scope is None  # the sign-in's own token

    def test_a_server_with_a_scope_gets_a_token_for_it(self):
        defn = _def(endpoint="https://x/mcp", auth="user", scope="api://x/mcp.access")
        server = _make_server(defn, None, None, _UserAuth)
        assert server.client.transport.auth.scope == "api://x/mcp.access"

    def test_any_other_server_does_not(self):
        server = _make_server(_def(endpoint="https://x/mcp"), None, None, _UserAuth)
        assert server.client.transport.auth is None

    def test_without_a_user_an_auth_user_server_is_left_out(self, mock_settings):
        defs = [
            _def(name="As user", endpoint="https://a/mcp", auth="user"),
            _def(name="Plain", endpoint="https://b/mcp"),
        ]
        with patch("orionbelt_chat.mcp_servers.load_server_defs", return_value=(defs, [])):
            assert [name for name, _ in get_mcp_servers_named()] == ["Plain"]
            with_user = get_mcp_servers_named(user_auth=_UserAuth)
            assert [name for name, _ in with_user] == ["As user", "Plain"]
