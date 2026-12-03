# SPDX-FileCopyrightText: RALFORION d.o.o.
#
# SPDX-License-Identifier: BUSL-1.1

"""Configuration management via Pydantic Settings."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """OrionBelt Chat configuration loaded from environment variables or .env file."""

    # ── LLM providers ──────────────────────────────────────────
    # Primary: OpenRouter
    openrouter_api_key: str = ""
    openrouter_default_model: str = "anthropic/claude-sonnet-4-5"

    # Local: mlx-openai-server (primary local option for Apple Silicon)
    mlx_base_url: str = "http://localhost:8000/v1"
    mlx_default_model: str = "mlx-community/Qwen2.5-14B-Instruct-4bit"

    # Local: Ollama (cross-platform fallback)
    ollama_base_url: str = "http://localhost:11434/v1"
    ollama_default_model: str = "qwen2.5:14b"

    # Direct provider keys (optional, bypass OpenRouter)
    anthropic_api_key: str = ""
    anthropic_default_model: str = "claude-sonnet-4-6"
    openai_api_key: str = ""
    openai_default_model: str = "gpt-4o"

    # ── Default provider on startup ────────────────────────────
    # Values: "openrouter" | "mlx" | "ollama" | "anthropic" | "openai"
    default_provider: str = "openrouter"
    default_model: str = ""  # if empty, uses provider default above

    # ── MCP servers ─────────────────────────────────────────
    # Each server can be configured as either:
    #   - a local directory path  → stdio transport (spawns subprocess)
    #   - an HTTP(S) URL          → Streamable HTTP transport (remote)
    # Set the *_dir variable to a path or URL accordingly.
    analytics_server_dir: str = ""
    semantic_layer_server_dir: str = ""
    # `user` to send each request to that server with the signed-in user's
    # access token. The Semantic Layer MCP server in `MCP_AUTH_MODE=oidc_user`
    # then acts as that user, down to the warehouse; Analytics with
    # `MCP_AUTH=jwt` checks the token, and its connections with
    # `DB_<NAME>_AUTH=user` query as that user. Needs sign-in (OIDC_ISSUER)
    # and an HTTP(S) URL above. Empty sends no user token.
    analytics_server_auth: str = ""
    semantic_layer_server_auth: str = ""
    # With *_AUTH=user, the scope of a token for that server alone, asked for
    # with the sign-in's refresh token: on Entra ID, which issues a token for
    # one API at a time, the API's scope (`api://<app>/mcp.access`); on
    # Keycloak, an optional client scope with an Audience mapper. Empty sends
    # the sign-in's own token.
    analytics_server_scope: str = ""
    semantic_layer_server_scope: str = ""

    # Path to a YAML file declaring additional MCP servers (see
    # mcp_servers.example.yaml). When empty, `mcp_servers.yaml` is looked
    # for in the working directory and then in the Chainlit app root.
    # Servers declared there are added to the two above; reusing one of
    # their names replaces it.
    mcp_servers_file: str = ""

    # ── MCP sampling ────────────────────────────────────────
    # When true (default), advertises the sampling.tools capability and
    # answers `sampling/createMessage` requests using the env-configured
    # default model. Set to false to disable server-initiated LLM calls
    # (cost / privacy kill switch); servers will then fall back to whatever
    # manual review path they implement.
    mcp_allow_sampling: bool = True

    # ── MCP elicitation ─────────────────────────────────────
    # When true (default), advertises the elicitation capability (form and URL
    # mode) so a server can ask the user for input mid tool call — over
    # `elicitation/create` up to protocol 2025-11-25, inside an
    # `InputRequiredResult` from 2026-07-28. Every request waits for the user,
    # who can always decline, so unlike sampling there is no per-server opt-in.
    mcp_allow_elicitation: bool = True
    # How long an elicitation prompt waits for the user before it counts as
    # cancelled. The wait is part of the tool call, so keep it well inside
    # TOOL_CALL_TIMEOUT_SECONDS.
    mcp_elicitation_timeout_seconds: int = 120

    # ── System prompt ───────────────────────────────────────
    # Path to the markdown/text file holding the agent's system prompt.
    # If empty, defaults to `system_prompt.md` at the project root.
    # If the file is missing, an embedded fallback prompt is used.
    system_prompt_file: str = ""

    # ── Agent skills ────────────────────────────────────────
    # Directories holding Agent Skills: a folder per skill, each with a
    # SKILL.md (see orionbelt_chat/skills.py). Several can be given, separated
    # like PATH (`:`, or `;` on Windows). When empty, `skills/` in the working
    # directory and in the Chainlit app root are both used, if they exist.
    skills_dir: str = ""

    # ── Dashboards ──────────────────────────────────────────
    # Where the browser loads Perspective from, for dashboards of query
    # results, and vis-network, for graphs in them: a base holding the npm
    # layout, `@perspective-dev/<pkg>@<ver>/` and `vis-network@<ver>/`.
    # Point it at a mirror for deployments that cannot reach the public CDN.
    perspective_cdn_url: str = "https://cdn.jsdelivr.net/npm"

    # ── Timeouts ────────────────────────────────────────────
    # Budget for the entire tool-call phase of a single agent turn (covers
    # all tool calls the model issues in that turn, plus any MCP sampling
    # round-trips back to the client). Raised from the previous 120s to
    # accommodate slow tools like ontology generation on large schemas
    # combined with server-initiated MCP sampling. Override per-deployment.
    tool_call_timeout_seconds: int = 300

    # Per-request timeout passed to pydantic-ai's MCP transport (HTTP request
    # timeout for streamable-HTTP, equivalent for stdio). Must be at least as
    # large as the slowest individual tool call you expect.
    mcp_request_timeout_seconds: int = 300

    # ── Sign-in (OpenID Connect) ────────────────────────────
    # Off unless OIDC_ISSUER is set. Then every user signs in with the identity
    # provider (Keycloak, Entra ID, Okta, ...) before the chat opens; the
    # client is this app's own confidential client there. Needs
    # CHAINLIT_AUTH_SECRET too, and CHAINLIT_URL behind a proxy. See the
    # README's "Sign-in (SSO)" section.
    oidc_issuer: str = ""
    oidc_client_id: str = ""
    # One of the two. The file is read on each use, so a rotated secret is
    # picked up without a restart.
    oidc_client_secret: str = ""
    oidc_client_secret_file: str = ""
    # How the secret is presented: `client_secret_post` (in the request body)
    # or `client_secret_basic` (HTTP Basic), as the client is registered at
    # the IdP. Okta registers clients for Basic by default.
    oidc_client_auth: str = "client_secret_post"
    # Add `offline_access` for a sign-in that outlives the IdP's own session
    # (and on Entra ID, where it is the only way to get a refresh token).
    oidc_scopes: str = "openid profile email"
    # The login button reads "Continue with <name>"; the name is also part of
    # the redirect URI registered at the IdP: <CHAINLIT_URL>/auth/oauth/<name>/callback
    oidc_provider_name: str = "SSO"
    # Comma-separated roles or groups, any one of which admits a user. Empty
    # admits everyone the identity provider signs in for this client.
    oidc_allowed_roles: str = ""
    # Claims holding a user's roles and groups, read from the ID token and
    # from the access token when it is a JWT. A dot reaches into an object.
    oidc_role_claims: str = "roles,groups,realm_access.roles"
    # Claims naming the user, first present wins (an unverified email is skipped).
    oidc_user_claims: str = "preferred_username,email,sub"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        # `.env` is shared with things that are not settings of this app: an
        # MCP server's API key, named from mcp_servers.yaml as `${TAVILY_API_KEY}`,
        # lives there too. Pydantic-settings validates every key in the file,
        # so the default `extra="forbid"` turned one such line into a
        # ValidationError at *import* of this module — before any UI existed to
        # report it. Unknown keys are the file working as intended.
        extra="ignore",
    )


# Global settings instance
settings = Settings()
