# SPDX-FileCopyrightText: RALFORION d.o.o.
#
# SPDX-License-Identifier: BUSL-1.1

"""Tests for declarative MCP server configuration."""

from unittest.mock import patch

import pytest
from dotenv import dotenv_values

from orionbelt_chat.mcp_config import (
    McpConfigError,
    ServerDef,
    config_path,
    load_from_file,
    load_server_defs,
    parse_server,
)

#: The real reader, for the few tests that need actual files on disk; the
#: module-wide `no_dotenv` fixture stubs the name everywhere else.
_real_dotenv_values = dotenv_values


def _write(tmp_path, text: str):
    path = tmp_path / "mcp_servers.yaml"
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture(autouse=True)
def no_dotenv():
    """No test may read the developer's real `.env`.

    `${VAR}` resolves through it, so a developer who follows the README and
    puts TAVILY_API_KEY in `.env` would otherwise turn the "unset variable"
    tests green-to-red depending on their own machine.
    """
    with patch("orionbelt_chat.mcp_config.dotenv_values", return_value={}):
        yield


@pytest.fixture
def env(tmp_path):
    """Settings with no built-in servers and no config file, unless a test says so."""
    with patch("orionbelt_chat.mcp_config.settings") as settings:
        settings.analytics_server_dir = ""
        settings.semantic_layer_server_dir = ""
        settings.analytics_server_auth = ""
        settings.semantic_layer_server_auth = ""
        settings.analytics_server_scope = ""
        settings.semantic_layer_server_scope = ""
        settings.mcp_servers_file = ""
        settings.oidc_issuer = ""
        yield settings


class TestParseServer:
    def test_http_endpoint(self):
        defn = parse_server({"name": "W", "endpoint": "https://x.example/mcp"}, "cfg")
        assert defn.is_url
        assert defn.name == "W"
        assert defn.sampling is False

    def test_directory_endpoint_with_module(self):
        defn = parse_server({"name": "A", "endpoint": "../a", "module": "a_mod"}, "cfg")
        assert not defn.is_url
        assert defn.module == "a_mod"

    def test_arbitrary_command(self):
        defn = parse_server(
            {"name": "FS", "command": "npx", "args": ["-y", "server-fs", "/data"]}, "cfg"
        )
        assert defn.command == "npx"
        assert defn.args == ("-y", "server-fs", "/data")

    def test_sampling_flag(self):
        defn = parse_server({"name": "S", "endpoint": "https://x/mcp", "sampling": True}, "cfg")
        assert defn.sampling is True

    def test_http_headers(self):
        defn = parse_server(
            {
                "name": "S",
                "endpoint": "https://x.example/mcp",
                "headers": {"Authorization": "Bearer token"},
            },
            "cfg",
        )
        assert defn.headers == {"Authorization": "Bearer token"}

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            (True, True),
            (False, False),
            # A template tool that quotes YAML scalars must not flip the meaning:
            # bool("false") is True, which would silently grant LLM access.
            ("true", True),
            ("false", False),
            ("TRUE", True),
            ("no", False),
            ("on", True),
            (None, False),
        ],
    )
    def test_sampling_accepts_only_real_booleans(self, value, expected):
        entry = {"name": "S", "endpoint": "https://x/mcp"}
        if value is not None:
            entry["sampling"] = value
        assert parse_server(entry, "cfg").sampling is expected

    def test_sampling_rejects_anything_else(self):
        with pytest.raises(McpConfigError, match="must be true or false"):
            parse_server({"name": "S", "endpoint": "https://x/mcp", "sampling": "maybe"}, "cfg")

    @pytest.mark.parametrize("key", ["skills", "instructions"])
    def test_skills_and_instructions_default_on(self, key):
        defn = parse_server({"name": "S", "endpoint": "https://x/mcp"}, "cfg")
        assert getattr(defn, key) is True

    @pytest.mark.parametrize("key", ["skills", "instructions"])
    @pytest.mark.parametrize(("value", "expected"), [(False, False), ("off", False), ("yes", True)])
    def test_skills_and_instructions_can_be_switched(self, key, value, expected):
        defn = parse_server({"name": "S", "endpoint": "https://x/mcp", key: value}, "cfg")
        assert getattr(defn, key) is expected

    @pytest.mark.parametrize("key", ["skills", "instructions"])
    def test_a_bad_value_names_its_field(self, key):
        with pytest.raises(McpConfigError, match=f"'{key}' must be true or false"):
            parse_server({"name": "S", "endpoint": "https://x/mcp", key: "maybe"}, "cfg")

    def test_env_is_stringified(self):
        defn = parse_server({"name": "E", "command": "x", "env": {"PORT": 8080}}, "cfg")
        assert defn.env == {"PORT": "8080"}


class TestParseServerRejects:
    """Ambiguity is refused rather than guessed at — a server that starts on the
    wrong transport is much harder to diagnose than one that will not load."""

    def test_missing_name(self):
        with pytest.raises(McpConfigError, match="'name' is required"):
            parse_server({"endpoint": "https://x/mcp"}, "cfg")

    def test_neither_endpoint_nor_command(self):
        with pytest.raises(McpConfigError, match="either 'endpoint' or 'command'"):
            parse_server({"name": "X"}, "cfg")

    def test_both_endpoint_and_command(self):
        with pytest.raises(McpConfigError, match="not both"):
            parse_server({"name": "X", "endpoint": "https://x/mcp", "command": "y"}, "cfg")

    def test_directory_without_module(self):
        with pytest.raises(McpConfigError, match="needs 'module'"):
            parse_server({"name": "X", "endpoint": "../somewhere"}, "cfg")

    def test_module_with_http_endpoint(self):
        with pytest.raises(McpConfigError, match="does not apply to an HTTP endpoint"):
            parse_server({"name": "X", "endpoint": "https://x/mcp", "module": "m"}, "cfg")

    def test_args_without_command(self):
        with pytest.raises(McpConfigError, match="only applies to a 'command' server"):
            parse_server({"name": "X", "endpoint": "https://x/mcp", "args": ["a"]}, "cfg")

    def test_not_a_mapping(self):
        with pytest.raises(McpConfigError, match="must be a mapping"):
            parse_server("just a string", "cfg")

    def test_args_not_a_list_of_strings(self):
        with pytest.raises(McpConfigError, match="list of strings"):
            parse_server({"name": "X", "command": "y", "args": [1, 2]}, "cfg")

    def test_headers_not_a_mapping(self):
        with pytest.raises(McpConfigError, match="'headers' must be a mapping"):
            parse_server({"name": "X", "endpoint": "https://x/mcp", "headers": ["x"]}, "cfg")

    def test_headers_only_apply_to_http_endpoints(self):
        with pytest.raises(McpConfigError, match="only applies to an HTTP endpoint"):
            parse_server(
                {
                    "name": "X",
                    "endpoint": "../server",
                    "module": "server",
                    "headers": {"Authorization": "Bearer token"},
                },
                "cfg",
            )

    def test_headers_do_not_apply_to_command_servers(self):
        with pytest.raises(McpConfigError, match="only applies to an HTTP endpoint"):
            parse_server(
                {
                    "name": "X",
                    "command": "server",
                    "headers": {"Authorization": "Bearer token"},
                },
                "cfg",
            )


class TestLoadFromFile:
    def test_reads_multiple_servers(self, tmp_path):
        path = _write(
            tmp_path,
            """
            servers:
              - name: One
                endpoint: https://one.example/mcp
              - name: Two
                command: npx
                args: ["-y", "two"]
            """,
        )
        defs = load_from_file(path)
        assert [d.name for d in defs] == ["One", "Two"]

    def test_empty_file_is_not_an_error(self, tmp_path):
        assert load_from_file(_write(tmp_path, "")) == []

    def test_empty_servers_list(self, tmp_path):
        assert load_from_file(_write(tmp_path, "servers:\n")) == []

    def test_missing_servers_key(self, tmp_path):
        with pytest.raises(McpConfigError, match="top-level 'servers:' list"):
            load_from_file(_write(tmp_path, "other: 1"))

    def test_duplicate_names(self, tmp_path):
        text = "servers:\n  - {name: D, endpoint: 'https://a/mcp'}\n  - {name: D, command: x}\n"
        with pytest.raises(McpConfigError, match="duplicate server name"):
            load_from_file(_write(tmp_path, text))

    def test_malformed_yaml(self, tmp_path):
        with pytest.raises(McpConfigError):
            load_from_file(_write(tmp_path, "servers: [unclosed"))

    def test_missing_file(self, tmp_path):
        with pytest.raises(McpConfigError, match="no such file"):
            load_from_file(tmp_path / "absent.yaml")

    def test_error_names_the_offending_entry(self, tmp_path):
        path = _write(
            tmp_path,
            "servers:\n  - {name: Fine, endpoint: 'https://a/mcp'}\n  - {name: Broken}\n",
        )
        with pytest.raises(McpConfigError, match=r"\[1\] \(Broken\)"):
            load_from_file(path)


class TestConfigPath:
    def test_explicit_setting_wins(self, env, tmp_path):
        env.mcp_servers_file = str(tmp_path / "custom.yaml")
        assert config_path() == tmp_path / "custom.yaml"

    def test_explicit_missing_path_is_still_returned(self, env, tmp_path):
        # So a typo becomes a visible error rather than silence.
        env.mcp_servers_file = str(tmp_path / "typo.yaml")
        assert config_path() is not None

    def test_none_when_nothing_configured(self, env, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("CHAINLIT_APP_ROOT", str(tmp_path))
        assert config_path() is None

    def test_found_in_working_directory(self, env, tmp_path, monkeypatch):
        _write(tmp_path, "servers: []")
        monkeypatch.chdir(tmp_path)
        assert config_path() == tmp_path / "mcp_servers.yaml"


class TestLoadServerDefs:
    def test_builtins_only(self, env):
        env.analytics_server_dir = "https://a.example/mcp"
        with patch("orionbelt_chat.mcp_config.config_path", return_value=None):
            defs, errors = load_server_defs()
        assert [d.name for d in defs] == ["OrionBelt Analytics"]
        assert errors == []

    def test_builtin_declares_sampling(self, env):
        env.analytics_server_dir = "https://a.example/mcp"
        env.semantic_layer_server_dir = "https://s.example/mcp"
        with patch("orionbelt_chat.mcp_config.config_path", return_value=None):
            defs, _ = load_server_defs()
        sampling = {d.name: d.sampling for d in defs}
        assert sampling == {"OrionBelt Analytics": True, "OrionBelt Semantic Layer": False}

    def test_file_servers_are_added_to_builtins(self, env, tmp_path):
        env.analytics_server_dir = "https://a.example/mcp"
        path = _write(tmp_path, "servers:\n  - {name: Extra, endpoint: 'https://e/mcp'}\n")
        with patch("orionbelt_chat.mcp_config.config_path", return_value=path):
            defs, errors = load_server_defs()
        assert [d.name for d in defs] == ["OrionBelt Analytics", "Extra"]
        assert errors == []

    def test_file_entry_overrides_a_builtin(self, env, tmp_path):
        env.analytics_server_dir = "https://from-env/mcp"
        path = _write(
            tmp_path,
            "servers:\n  - {name: OrionBelt Analytics, endpoint: 'https://from-file/mcp'}\n",
        )
        with patch("orionbelt_chat.mcp_config.config_path", return_value=path):
            defs, _ = load_server_defs()
        assert len(defs) == 1
        assert defs[0].endpoint == "https://from-file/mcp"

    def test_broken_file_reports_but_keeps_builtins(self, env, tmp_path):
        # A typo in the config must not take the working servers down with it.
        env.analytics_server_dir = "https://a.example/mcp"
        path = _write(tmp_path, "servers:\n  - {name: Broken}\n")
        with patch("orionbelt_chat.mcp_config.config_path", return_value=path):
            defs, errors = load_server_defs()
        assert [d.name for d in defs] == ["OrionBelt Analytics"]
        assert len(errors) == 1
        assert "Broken" in errors[0]

    def test_broken_file_entry_does_not_take_other_file_servers_down(self, env, tmp_path):
        env.analytics_server_dir = "https://a.example/mcp"
        path = _write(
            tmp_path,
            """
            servers:
              - name: DeepWiki
                endpoint: https://mcp.deepwiki.com/mcp
              - name: Tavily
                endpoint: https://mcp.tavily.com/mcp/
                headers:
                  Authorization: Bearer ${TAVILY_API_KEY}
            """,
        )
        with patch.dict("os.environ", {}, clear=True):
            with patch("orionbelt_chat.mcp_config.config_path", return_value=path):
                defs, errors = load_server_defs()
        assert [d.name for d in defs] == ["OrionBelt Analytics", "DeepWiki"]
        assert len(errors) == 1
        assert "TAVILY_API_KEY" in errors[0]


class TestServerDef:
    @pytest.mark.parametrize(
        ("endpoint", "expected"),
        [
            ("http://x/mcp", True),
            ("https://x/mcp", True),
            ("/opt/server", False),
            ("../server", False),
            ("", False),
        ],
    )
    def test_is_url(self, endpoint, expected):
        assert ServerDef(name="X", endpoint=endpoint).is_url is expected


class TestVariableExpansion:
    """`${VAR}` keeps API keys in the environment and out of the config file."""

    def test_expands_in_endpoint(self):
        with patch.dict("os.environ", {"SEARCH_KEY": "sk-123"}, clear=False):
            defn = parse_server(
                {"name": "S", "endpoint": "https://x.example/mcp?key=${SEARCH_KEY}"}, "cfg"
            )
        assert defn.endpoint == "https://x.example/mcp?key=sk-123"

    def test_expands_in_env_values(self):
        with patch.dict("os.environ", {"BRAVE_API_KEY": "brave-abc"}, clear=False):
            defn = parse_server(
                {
                    "name": "B",
                    "command": "npx",
                    "args": ["-y", "@brave/brave-search-mcp-server"],
                    "env": {"BRAVE_API_KEY": "${BRAVE_API_KEY}"},
                },
                "cfg",
            )
        assert defn.env == {"BRAVE_API_KEY": "brave-abc"}

    def test_expands_in_header_values(self):
        with patch.dict("os.environ", {"DATA_API_KEY": "dc-123"}, clear=False):
            defn = parse_server(
                {
                    "name": "Data",
                    "endpoint": "https://data.example/mcp",
                    "headers": {"X-API-Key": "${DATA_API_KEY}"},
                },
                "cfg",
            )
        assert defn.headers == {"X-API-Key": "dc-123"}

    def test_expands_in_args(self):
        with patch.dict("os.environ", {"DATA_DIR": "/data"}, clear=False):
            defn = parse_server(
                {"name": "F", "command": "npx", "args": ["-y", "server-fs", "${DATA_DIR}"]}, "cfg"
            )
        assert defn.args == ("-y", "server-fs", "/data")

    def test_falls_back_to_dotenv(self):
        # Keys live in .env, which pydantic-settings parses without exporting
        # to os.environ — the file must still be consulted.
        with (
            patch("orionbelt_chat.mcp_config.dotenv_values", return_value={"TAVILY_KEY": "tv-9"}),
            patch.dict("os.environ", {}, clear=True),
        ):
            defn = parse_server({"name": "T", "endpoint": "https://t/mcp?k=${TAVILY_KEY}"}, "cfg")
        assert defn.endpoint == "https://t/mcp?k=tv-9"

    def test_unset_variable_is_an_error(self):
        # Never silently substitute "" — a server that connects without its
        # credentials fails much further from the cause.
        with patch.dict("os.environ", {}, clear=True):
            with pytest.raises(McpConfigError, match="NOT_SET_ANYWHERE"):
                parse_server(
                    {"name": "S", "endpoint": "https://x/mcp?k=${NOT_SET_ANYWHERE}"}, "cfg"
                )

    def test_unset_variable_does_not_take_other_servers_down(self, env, tmp_path):
        env.analytics_server_dir = "https://a.example/mcp"
        path = _write(
            tmp_path, "servers:\n  - {name: S, endpoint: 'https://x/mcp?k=${NOPE_KEY}'}\n"
        )
        with patch.dict("os.environ", {}, clear=True):
            with patch("orionbelt_chat.mcp_config.config_path", return_value=path):
                defs, errors = load_server_defs()
        assert [d.name for d in defs] == ["OrionBelt Analytics"]
        assert "NOPE_KEY" in errors[0]

    def test_value_without_a_placeholder_is_untouched(self):
        # The common case must not pay for a .env read.
        with patch("orionbelt_chat.mcp_config._env_lookup", side_effect=AssertionError) as lookup:
            defn = parse_server({"name": "S", "endpoint": "https://x/mcp"}, "cfg")
        assert defn.endpoint == "https://x/mcp"
        lookup.assert_not_called()


class TestPlaceholderTypos:
    """A placeholder that does not match `${NAME}` must not reach the server.

    The fast path keys on `"${" in value` while substitution matches only
    `[A-Za-z_][A-Za-z0-9_]*`, so spellings in between — hyphens, spaces,
    shell-style defaults — used to pass through as literal text and surface as
    someone else's 401 instead of a config error.
    """

    @pytest.mark.parametrize(
        "endpoint",
        [
            "https://x/mcp?k=${BRAVE-API-KEY}",
            "https://x/mcp?k=${ BRAVE_API_KEY }",
            "https://x/mcp?k=${BRAVE_API_KEY:-fallback}",
            "https://x/mcp?k=${}",
        ],
    )
    def test_near_miss_placeholder_is_rejected(self, endpoint):
        with pytest.raises(McpConfigError, match="placeholder"):
            parse_server({"name": "S", "endpoint": endpoint}, "cfg")

    def test_bare_dollar_name_is_left_alone(self):
        # `$VAR` without braces is not a placeholder at all — some servers take
        # a literal `$` in a path or query, and nothing here promised to expand
        # it, so it must not become an error either.
        defn = parse_server({"name": "S", "endpoint": "https://x/mcp?k=$BRAVE"}, "cfg")
        assert defn.endpoint == "https://x/mcp?k=$BRAVE"

    def test_expanded_value_may_itself_contain_a_placeholder(self):
        # The check reads the template, not the result: `${` arriving from the
        # environment is the value the user asked for, not their typo.
        with patch.dict("os.environ", {"WEIRD": "a${b"}, clear=False):
            defn = parse_server({"name": "S", "endpoint": "https://x/${WEIRD}"}, "cfg")
        assert defn.endpoint == "https://x/a${b"


class TestEnvOnHttpEndpoint:
    """`env:` has no subprocess to reach on an HTTP endpoint."""

    def test_env_with_url_is_rejected(self):
        # Copying the Brave demo's env: onto a remote entry used to load
        # cleanly and connect unauthenticated, looking healthy in the panel.
        with pytest.raises(McpConfigError, match="'headers'"):
            parse_server(
                {"name": "S", "endpoint": "https://x/mcp", "env": {"BRAVE_API_KEY": "k"}}, "cfg"
            )

    def test_env_with_command_is_fine(self):
        defn = parse_server({"name": "S", "command": "npx", "env": {"BRAVE_API_KEY": "k"}}, "cfg")
        assert defn.env == {"BRAVE_API_KEY": "k"}

    def test_env_with_directory_endpoint_is_fine(self):
        defn = parse_server(
            {"name": "S", "endpoint": "../s", "module": "s", "env": {"LOG_LEVEL": "debug"}}, "cfg"
        )
        assert defn.env == {"LOG_LEVEL": "debug"}


class TestStringMappingCoercion:
    """YAML scalars that are not strings must not be quietly rewritten."""

    @pytest.mark.parametrize("value", [True, False, None])
    def test_bool_and_null_are_rejected(self, value):
        # `X-Debug: yes` parses as a bool and would go out as "True".
        with pytest.raises(McpConfigError, match="must be a string"):
            parse_server(
                {"name": "S", "endpoint": "https://x/mcp", "headers": {"X-Debug": value}}, "cfg"
            )

    def test_numbers_stringify(self):
        defn = parse_server(
            {"name": "S", "endpoint": "https://x/mcp", "headers": {"X-Count": 7}}, "cfg"
        )
        assert defn.headers == {"X-Count": "7"}


class TestDotenvSearch:
    """`.env` is looked for beside the config file, not only in the cwd."""

    def test_reads_dotenv_next_to_the_config_file(self, env, tmp_path, monkeypatch):
        # The pip-installed shape: config and .env together in the app root,
        # launched from somewhere else entirely.
        app_root = tmp_path / "app-root"
        app_root.mkdir()
        (app_root / ".env").write_text("TAVILY_API_KEY=tv-from-app-root\n", encoding="utf-8")
        config = app_root / "mcp_servers.yaml"
        config.write_text(
            "servers:\n  - {name: T, endpoint: 'https://t/mcp?k=${TAVILY_API_KEY}'}\n",
            encoding="utf-8",
        )
        env.mcp_servers_file = str(config)

        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        monkeypatch.chdir(elsewhere)

        with patch("orionbelt_chat.mcp_config.dotenv_values", side_effect=_real_dotenv_values):
            with patch.dict("os.environ", {}, clear=True):
                defs, errors = load_server_defs()

        assert errors == []
        assert defs[0].endpoint == "https://t/mcp?k=tv-from-app-root"

    def test_process_environment_still_wins(self, env, tmp_path, monkeypatch):
        (tmp_path / ".env").write_text("TAVILY_API_KEY=from-file\n", encoding="utf-8")
        config = tmp_path / "mcp_servers.yaml"
        config.write_text(
            "servers:\n  - {name: T, endpoint: 'https://t/mcp?k=${TAVILY_API_KEY}'}\n",
            encoding="utf-8",
        )
        env.mcp_servers_file = str(config)
        monkeypatch.chdir(tmp_path)

        with patch("orionbelt_chat.mcp_config.dotenv_values", side_effect=_real_dotenv_values):
            with patch.dict("os.environ", {"TAVILY_API_KEY": "from-environ"}, clear=True):
                defs, _ = load_server_defs()

        assert defs[0].endpoint == "https://t/mcp?k=from-environ"


class TestUserAuth:
    """`auth: user` sends the signed-in user's token; refused where it cannot work."""

    @pytest.fixture
    def signed_in(self, env):
        env.oidc_issuer = "https://idp.example/realms/r"
        return env

    def test_an_http_server_acting_as_the_user(self, signed_in):
        defn = parse_server({"name": "S", "endpoint": "https://s/mcp", "auth": "User"}, "cfg")
        assert defn.auth == "user"

    def test_no_auth_by_default(self, signed_in):
        assert parse_server({"name": "S", "endpoint": "https://s/mcp"}, "cfg").auth == ""

    @pytest.mark.parametrize(
        ("entry", "message"),
        [
            ({"endpoint": "https://s/mcp", "auth": "bearer"}, "can only be 'user'"),
            ({"command": "npx", "auth": "user"}, "needs an HTTP endpoint"),
            ({"endpoint": "../srv", "module": "m", "auth": "user"}, "needs an HTTP endpoint"),
            (
                {"endpoint": "https://s/mcp", "auth": "user", "headers": {"authorization": "x"}},
                "remove the 'Authorization' header",
            ),
        ],
    )
    def test_what_cannot_carry_the_users_token_is_refused(self, signed_in, entry, message):
        with pytest.raises(McpConfigError, match=message):
            parse_server({"name": "S", **entry}, "cfg")

    def test_without_sign_in_there_is_no_user_to_act_as(self, env):
        with pytest.raises(McpConfigError, match="OIDC_ISSUER"):
            parse_server({"name": "S", "endpoint": "https://s/mcp", "auth": "user"}, "cfg")

    def test_a_builtin_acts_as_the_user_from_its_setting(self, signed_in):
        signed_in.semantic_layer_server_dir = "https://obsl-mcp/mcp"
        signed_in.semantic_layer_server_auth = "user"
        signed_in.analytics_server_dir = "https://analytics/mcp"
        with patch("orionbelt_chat.mcp_config.config_path", return_value=None):
            defs, errors = load_server_defs()
        assert {d.name: d.auth for d in defs} == {
            "OrionBelt Analytics": "",
            "OrionBelt Semantic Layer": "user",
        }
        assert errors == []

    def test_a_builtin_that_cannot_act_as_the_user_is_reported_and_left_out(self, signed_in):
        signed_in.semantic_layer_server_dir = "../orionbelt-semantic-layer-mcp"
        signed_in.semantic_layer_server_auth = "user"
        signed_in.analytics_server_dir = "https://analytics/mcp"
        with patch("orionbelt_chat.mcp_config.config_path", return_value=None):
            defs, errors = load_server_defs()
        assert [d.name for d in defs] == ["OrionBelt Analytics"]
        assert len(errors) == 1
        assert "SEMANTIC_LAYER_SERVER_AUTH" in errors[0]
        assert "HTTP endpoint" in errors[0]


class TestScope:
    """`scope` asks for a token for that server alone, with `auth: user` only."""

    @pytest.fixture
    def signed_in(self, env):
        env.oidc_issuer = "https://idp.example/realms/r"
        return env

    def _server(self, **entry):
        return parse_server(
            {"name": "S", "endpoint": "https://s/mcp", "auth": "user", **entry}, "cfg"
        )

    def test_a_scope_is_kept_with_its_spaces_tidied(self, signed_in):
        assert self._server(scope="  api://obsl/mcp.access   offline_access ").scope == (
            "api://obsl/mcp.access offline_access"
        )

    def test_none_by_default(self, signed_in):
        assert self._server().scope == ""

    @pytest.mark.parametrize("scope", ['a"b', "back\\slash", "caf\u00e9", 42, ["oba"], " "])
    def test_what_is_no_oauth_scope_is_refused(self, signed_in, scope):
        with pytest.raises(McpConfigError, match="OAuth scopes"):
            self._server(scope=scope)

    def test_a_scope_without_auth_user_is_refused(self, signed_in):
        with pytest.raises(McpConfigError, match="needs 'auth: user'"):
            parse_server({"name": "S", "endpoint": "https://s/mcp", "scope": "oba"}, "cfg")

    def test_a_builtins_scope_comes_from_its_setting(self, signed_in):
        signed_in.analytics_server_dir = "https://analytics/mcp"
        signed_in.analytics_server_auth = "user"
        signed_in.analytics_server_scope = "api://oba/mcp.access"
        with patch("orionbelt_chat.mcp_config.config_path", return_value=None):
            defs, errors = load_server_defs()
        assert [(d.name, d.scope) for d in defs] == [
            ("OrionBelt Analytics", "api://oba/mcp.access")
        ]
        assert errors == []

    def test_a_builtins_scope_without_its_auth_names_the_setting(self, signed_in):
        signed_in.analytics_server_dir = "https://analytics/mcp"
        signed_in.analytics_server_scope = "oba"
        with patch("orionbelt_chat.mcp_config.config_path", return_value=None):
            defs, errors = load_server_defs()
        assert defs == []
        assert len(errors) == 1
        assert errors[0].startswith("ANALYTICS_SERVER_SCOPE (OrionBelt Analytics)")
