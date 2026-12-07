<!-- mcp-name: io.github.ralforion/orionbelt-chat -->
<p align="center">
  <img src="https://raw.githubusercontent.com/ralforion/orionbelt-chat/main/assets/ORIONBELT_Logo.png" alt="OrionBelt Logo" width="400">
</p>

<h1 align="center">OrionBelt Chat</h1>

<p align="center"><strong>AI-powered chat interface for OrionBelt Analytics, Semantic Layer & Ontology Builder</strong></p>

[![Version](https://img.shields.io/badge/version-1.11.0-brightgreen.svg)](https://github.com/ralforion/orionbelt-chat)
[![PyPI](https://img.shields.io/pypi/v/orionbelt-chat.svg)](https://pypi.org/project/orionbelt-chat/)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![License: BUSL-1.1](https://img.shields.io/badge/License-BUSL--1.1-orange.svg)](https://github.com/ralforion/orionbelt-chat/blob/main/LICENSE)
[![Chainlit](https://img.shields.io/badge/Chainlit-2.10+-blue)](https://chainlit.io)
[![Pydantic AI](https://img.shields.io/badge/Pydantic_AI-2.10+-blue)](https://ai.pydantic.dev)

[![Docker Hub](https://img.shields.io/docker/v/ralforion/orionbelt-chat?logo=docker&logoColor=white&label=Docker%20Hub&color=2496ED&sort=semver)](https://hub.docker.com/r/ralforion/orionbelt-chat)
[![Docker pulls](https://img.shields.io/docker/pulls/ralforion/orionbelt-chat?logo=docker&logoColor=white&color=2496ED)](https://hub.docker.com/r/ralforion/orionbelt-chat)
[![Image size](https://img.shields.io/docker/image-size/ralforion/orionbelt-chat/latest?logo=docker&logoColor=white&color=2496ED)](https://hub.docker.com/r/ralforion/orionbelt-chat)

[![OpenRouter](https://img.shields.io/badge/OpenRouter-300%2B_Models-blueviolet)](https://openrouter.ai)
[![MLX](https://img.shields.io/badge/MLX-Apple_Silicon-black)](https://github.com/ml-explore/mlx)
[![Ollama](https://img.shields.io/badge/Ollama-Local_LLMs-green)](https://ollama.com)

A production-ready chat application that connects to the OrionBelt Analytics, Semantic Layer and Ontology Builder MCP servers, providing a conversational interface for database analysis, semantic modeling, ontology exploration, and interactive data visualization. Built with Chainlit and Pydantic AI, supporting multiple LLM providers (cloud and local).

> **Better Together:** Works seamlessly with [**OrionBelt Analytics**](https://github.com/ralfbecher/orionbelt-analytics) and [**OrionBelt Semantic Layer**](https://github.com/ralfbecher/orionbelt-semantic-layer). Connect to both MCP servers simultaneously for schema-aware ontology generation, semantic modeling, guaranteed-correct SQL compilation, and interactive chart rendering. Add [**OrionBelt Ontology Builder**](https://github.com/ralfbecher/orionbelt-ontology-builder) to ask the ontology open in it, and see its SPARQL results as graphs, charts and tables.

<p align="center">
  <img src="https://raw.githubusercontent.com/ralforion/orionbelt-chat/main/assets/OrionBelt_Chat_1_Start.jpg" alt="OrionBelt Chat — Startup with connected MCP servers" width="800">
</p>
<p align="center"><em>Startup — connected MCP servers, provider & model selection</em></p>

<p align="center">
  <img src="https://raw.githubusercontent.com/ralforion/orionbelt-chat/main/assets/OrionBelt_Chat_2_Ontology.jpg" alt="OrionBelt Chat — Ontology generation pipeline with file download" width="800">
</p>
<p align="center"><em>Full pipeline — schema analysis, ontology generation, semantic enrichment & file download</em></p>

<p align="center">
  <img src="https://raw.githubusercontent.com/ralforion/orionbelt-chat/main/assets/OrionBelt_Chat_3_Dashboard.jpg" alt="OrionBelt Chat — an interactive Perspective dashboard beside the chat" width="800">
</p>
<p align="center"><em>Dashboards — KPI tiles, line, heatmap & bar charts drawn by Perspective beside the chat, each naming the query result it draws</em></p>

<p align="center">
  <img src="https://raw.githubusercontent.com/ralforion/orionbelt-chat/main/assets/OrionBelt_Chat_4_Dashboard_Rows.jpg" alt="OrionBelt Chat — a dashboard result's query and its rows" width="800">
</p>
<p align="center"><em>Traceable — each result's query and its rows, as the query returned them, one click away</em></p>

<p align="center">
  <img src="https://raw.githubusercontent.com/ralforion/orionbelt-chat/main/assets/OrionBelt_Chat_5_Graph.jpg" alt="OrionBelt Chat — a SPARQL result from OrionBelt Ontology Builder drawn as a graph" width="800">
</p>
<p align="center"><em>Graphs — a SPARQL result from OrionBelt Ontology Builder: each named pizza linked to its toppings, the shared ones at the centre</em></p>

## Key Features

### Multi-Provider LLM Support

- **OpenRouter** - Access 300+ models via single API (recommended for production)
- **MLX** - Local inference on Apple Silicon with mlx-openai-server
- **Ollama** - Cross-platform local inference with easy setup
- **Anthropic** - Direct API access (bypass OpenRouter)
- **OpenAI** - Direct API access (bypass OpenRouter)

### MCP Integration

- **The OrionBelt servers together** - Analytics and Semantic Layer connect side by side, and the Ontology Builder joins with one `mcp_servers.yaml` entry to answer questions about the ontology open in it
- **Graceful degradation** - One unreachable server won't block the app; agent starts with available servers
- **Auto-reconnection** - Detects MCP session loss and reconnects automatically
- **Tool call resilience** - Retries failed tool calls up to 3 times; preserves conversation context on errors
- **Flexible transport** - Stdio (local subprocess) or Streamable HTTP (remote) per server
- **MCP sampling (with tools)** - Servers can delegate LLM calls back to the chat client via `sampling/createMessage`. The client advertises the `sampling.tools` sub-capability so servers can include tool definitions; sampling requests are handled by the env-configured default model (`DEFAULT_PROVIDER` + the matching `*_DEFAULT_MODEL`)
- **Server instructions** - The instructions a server sends when it connects reach the model, each under its server's name so they cannot be mistaken for another server's; switch one off with `instructions: false`
- **MCP elicitation** - Servers can ask the user for input mid tool call. Form mode renders the server's schema as an in-chat form the user reviews before submitting, with Submit / Decline / Cancel; URL mode shows the full link with its domain highlighted and warnings for look-alike or unencrypted hosts, and opens it only when the user clicks. Handles both protocol 2025-11-25 (`elicitation/create`) and 2026-07-28 (the tool call returns an `InputRequiredResult` and is retried with the answer)
- **Tool visibility** - Collapsible steps show tool calls with arguments and results
- **Multi-turn context** - Full conversation history management with Pydantic AI

### Agent Skills

- **`SKILL.md` folders** - Drop [Agent Skills](https://agentskills.io) into a `skills/` directory: a folder per skill, each with a `SKILL.md` (YAML frontmatter plus markdown instructions) and any reference files it needs. A skill written for another agent works here too
- **Skills from MCP servers** - A connected server that publishes skills as `skill://<name>/SKILL.md` resources — FastMCP's `SkillsDirectoryProvider`, as OrionBelt Analytics does — has them offered alongside the local ones, read over the same connection; switch a server's off with `skills: false`
- **Progressive disclosure** - Only each skill's name and description go out with a request; the assistant loads a skill's full instructions with `load_skill` when a task matches, and a bundled file with `read_skill_file` only when the instructions point to it
- **Kept in context** - A loaded skill is never trimmed out of the conversation history, so the assistant keeps following it for the rest of the task
- **Instructions only** - Nothing in a skill directory is executed; bundled scripts can be read but not run
- **Switch skills on and off** - A **Skills** button sits right of **Upload** under the message box, so it is in reach however long the chat gets; it opens a floating, scrollable checklist of every skill with its description and where it comes from — `local` or the server's name — plus *All* / *None*. Unticking one takes it out of the running chat at once, history kept; the choice is remembered in this browser (a cookie), so it carries into the next chat and is each user's own on a shared deployment. The greeting shows how many are on, with a **Manage** button to the same pane
- **Visible** - A skill that was skipped is named in the greeting with the reason. Loading a skill shows as a **Skill: name** step, and the answer it shaped ends with a *Skills used* line

### Interactive Dashboards

- **Query results, charted beside the chat** - Ask for a chart or a dashboard and it opens in a pane to the right of the conversation, drawn in the browser by [Perspective](https://perspective-dev.github.io), with every chart it ships: vertical and horizontal bars, line, area, scatter, X/Y line and scatter, heatmap, treemap, sunburst, OHLC and candlestick, plus KPI tiles and tables or pivot tables. Drag the pane wider and the views sit side by side; a card in the chat opens the dashboard again
- **The rows never pass through the model twice** - Every query result that holds a table (OrionBelt Analytics `execute_sql_query`, OrionBelt Semantic Layer `execute_query`, OrionBelt Ontology Builder `sparql_query`, or the same shapes from any MCP server) is kept by the chat under an id such as `r1`. The assistant lays out a dashboard by naming those ids in its `show_dashboard` tool, so a chart shows exactly the rows the query returned, and drawing one costs a few lines of JSON instead of every row
- **Graphs of how things link** - A SPARQL CONSTRUCT or DESCRIBE result, or any two columns that name related things (a class and its superclass), is drawn as a network by [vis-network](https://visjs.github.io/vis-network/docs/network/): things as dots sized by their links, so the hubs read at a glance, literals as boxes of text, and each link labelled by its predicate. Drag, zoom, and hover for full IRIs
- **SPARQL results keep their types** - RDF literals from the OrionBelt Ontology Builder arrive as their values: a count as a number to chart, an `xsd:date` as a date, a language-tagged label as its text
- **Explore without another turn** - Re-pivot, filter, sort or switch the chart type of any view in the pane itself
- **Change it in the chat or by hand** - Ask the assistant to change a dashboard and it is redrawn in place. What you change by hand is kept: the dashboard reopens as you left it, and the assistant is told what it shows now with your next message, so *"in the chart I just changed, show revenue next to orders"* works
- **Traceable** - Each chart's title names the result it draws, *Orders by region (r2)*. Under the dashboard, each result's line shows its query on hover and opens its rows, as the query returned them, in a data grid
- **Self-correcting** - A layout that names a result or a column that does not exist goes back to the assistant with the ones that do, so it fixes the layout, or runs the query it needs, instead of drawing an empty chart
- **Loads on demand** - Perspective (WebAssembly, about 5 MB) loads from a CDN the first time a dashboard opens, and vis-network (about 650 KB) the first time a graph does; `PERSPECTIVE_CDN_URL` points both at a mirror for deployments without internet access. No Python dependency is added

### Charts from MCP Tools

Charts an MCP tool draws itself, such as OrionBelt Analytics' `generate_chart`, still render inline:

- **Native Plotly rendering** - Charts render inline via Chainlit's bundled Plotly.js (no Python plotly package needed)
- **FastMCP Apps integration** - Fetches chart data from `ui://` resource URIs returned by MCP tools
- **Multiple chart types** - Bar, line, scatter, heatmap with auto-detection
- **Multiple extraction strategies** - Handles Plotly figure dicts, `Plotly.newPlot()` in HTML, and bare trace arrays

### Mermaid Diagrams

- **Client-side rendering** - Mermaid.js loaded from CDN renders `erDiagram`, `flowchart`, `sequenceDiagram`, and other diagram types inline
- **Auto-detection** - Mermaid syntax in MCP tool results is automatically surfaced as a rendered diagram
- **Theme-aware** - Diagrams re-render when switching between light and dark mode

### File Uploads

- **Upload button in the composer** - An **Upload** button sits next to the message input for the whole session, so a model or ontology can be attached at any point in the conversation; the paperclip works too
- **Handle-based injection** - The file is stored in the session under a handle (`@upload:model.yaml`); the model passes the handle as a tool argument and the client substitutes the real content just before the MCP call
- **No context cost** - A 200 KB model never enters the prompt and never has to be re-emitted by the LLM, so nothing is truncated by `max_tokens`
- **Format detection** - Extension plus content sniffing tells an OBML model from plain YAML and Turtle from RDF/XML, so the assistant routes it to the right tool (`load_model`, `load_my_ontology`)
- **YAML → JSON on demand** - Appending `#json` to a handle (`@upload:model.yaml#json`) converts the file on the way through, so a native OBML **YAML** upload works with arguments that take a JSON object, such as `load_model(model=…)`
- **Session-scoped** - Handles stay valid for the whole conversation; small files (<4 KB) are also inlined so the model can reason about them directly
- **Accepted formats** - `.yaml`, `.yml`, `.obml`, `.obsl`, `.json`, `.jsonld`, `.ttl`, `.turtle`, `.n3`, `.nt`, `.rdf`, `.owl` (UTF-8 text, up to 8 MB)

### File Downloads

- **Auto-detection** - Recognizes downloadable content in tool results and LLM response code blocks
- **Supported formats** - Turtle/RDF (.ttl), JSON, CSV, SQL, SPARQL, YAML, XML
- **Smart extraction** - Handles dict-shaped tool returns (e.g. `{'success': True, 'content': '@prefix ...'}`)
- **Inline attachments** - Download buttons appear directly in the response message

### Real-Time Streaming

- **Token-by-token streaming** - Smooth response rendering as the model generates
- **Thinking indicator** - Visual spinner while the model processes before responding
- **Tool call tracking** - Visual feedback for each MCP tool invocation with correct result matching
- **Stop generation** - Click the stop button or press **Escape** to cancel
- **Error handling** - Graceful failures with clear error messages

### Chainlit UI

- **Settings panel** - Switch providers and models on the fly; header updates live
- **Custom model input** - Override default models with specific versions
- **Customizable system prompt** - Edit `system_prompt.md` or set `SYSTEM_PROMPT_FILE` env var
- **Message recall** - Press **Arrow Up/Down** in the input to navigate message history
- **Responsive design** - Works on desktop and mobile browsers

### Single Sign-On

- **OpenID Connect sign-in** - Users sign in with Keycloak, Entra ID, Okta or any other OIDC provider before the chat opens; see [Sign-in (SSO)](#sign-in-sso)
- **Role-based admission** - Only users holding one of the roles or groups you name get in
- **The IdP stays in charge** - A user disabled or signed out at the identity provider is stopped at their next message, not when the 15-day session cookie runs out

## Quick Start

### Prerequisites

- **Python 3.11+** (3.13 recommended)
- **uv** package manager ([install](https://github.com/astral-sh/uv))
- **OrionBelt Analytics** and **Semantic Layer** repos cloned alongside this one
- Optional: **OrionBelt Ontology Builder** 1.34 or later, with its `api` extra ([setup](#configuration))

### Installation

```bash
# Clone the repository
cd orionbelt-chat

# Install dependencies
uv sync

# Copy environment template
cp .env.example .env

# Edit .env and add your API keys
```

### Configuration

Edit `.env` and configure your LLM provider:

**Option 1: OpenRouter (recommended for cloud)**

```bash
OPENROUTER_API_KEY=sk-or-v1-...
OPENROUTER_DEFAULT_MODEL=anthropic/claude-sonnet-4-5
DEFAULT_PROVIDER=openrouter
```

**Option 2: Anthropic direct**

```bash
ANTHROPIC_API_KEY=sk-ant-...
ANTHROPIC_DEFAULT_MODEL=claude-sonnet-4-6   # or claude-opus-4-6
DEFAULT_PROVIDER=anthropic
```

**Option 3: OpenAI direct**

```bash
OPENAI_API_KEY=sk-...
OPENAI_DEFAULT_MODEL=gpt-4o
DEFAULT_PROVIDER=openai
```

**Option 4: MLX local (Apple Silicon)**

```bash
# Start mlx-openai-server first:
mlx-openai-server launch \
  --model-path mlx-community/Qwen2.5-14B-Instruct-4bit \
  --model-type lm \
  --enable-auto-tool-choice \
  --port 8000

MLX_DEFAULT_MODEL=mlx-community/Qwen2.5-14B-Instruct-4bit
DEFAULT_PROVIDER=mlx
```

**Option 5: Ollama local (cross-platform)**

```bash
# Start Ollama first: ollama serve
OLLAMA_DEFAULT_MODEL=qwen2.5:14b
DEFAULT_PROVIDER=ollama
```

**MCP Server Paths:**

```bash
# Each can be a local directory (stdio) or HTTP(S) URL (Streamable HTTP):
ANALYTICS_SERVER_DIR=../orionbelt-analytics
SEMANTIC_LAYER_SERVER_DIR=../orionbelt-semantic-layer-mcp
# Remote example: ANALYTICS_SERVER_DIR=https://analytics.example.com/mcp
```

**Adding other MCP servers:**

The two variables above cover the OrionBelt servers. Any *other* MCP server —
someone else's, or your own — is declared in a YAML file. Copy
[`mcp_servers.example.yaml`](./mcp_servers.example.yaml) to `mcp_servers.yaml`
in the directory you launch from (or the app root, or anywhere with
`MCP_SERVERS_FILE=<path>`). The example file ships with working demos; the
three remote ones need no key and no install, so copying it as-is gives you
something to try on the next restart:

```yaml
servers:
  # ── Remote, over Streamable HTTP: no install, no API key ──
  - name: DeepWiki                       # ask questions about any public repo
    endpoint: https://mcp.deepwiki.com/mcp

  - name: Context7                       # current docs for most libraries
    endpoint: https://mcp.context7.com/mcp

  - name: World Bank Data360             # public indicators and time series
    endpoint: https://maimcpext.worldbank.org/ext/data360/mcp

  # ── Web search, remote: key lives in .env, not in this file ──
  # - name: Tavily
  #   endpoint: https://mcp.tavily.com/mcp/
  #   headers:
  #     Authorization: Bearer ${TAVILY_API_KEY}

  # ── Web search, local subprocess over stdio ──
  # - name: Brave Search
  #   command: npx
  #   args: ["-y", "@brave/brave-search-mcp-server"]
  #   env:
  #     BRAVE_API_KEY: ${BRAVE_API_KEY}

  # ── Public data, remote: key lives in .env, not in this file ──
  # - name: Data Commons
  #   endpoint: https://api.datacommons.org/mcp
  #   headers:
  #     X-API-Key: ${DATACOMMONS_API_KEY}

  # ── Fetch any URL as markdown (needs uvx on PATH) ──
  # - name: Fetch
  #   command: uvx
  #   args: ["mcp-server-fetch"]

  # ── Your own Python project, run as
  #    `uv run --directory <endpoint> python -m <module>` ──
  # - name: My Analytics
  #   endpoint: ../my-analytics
  #   module: my_analytics
  #   sampling: false      # opt in before the server may call back for LLM sampling
```

The demos in the example file, and where their keys come from:

| Server | Transport | Key |
|---|---|---|
| [DeepWiki](https://mcp.deepwiki.com/mcp) — Q&A over any public GitHub repo | HTTP | none |
| [Context7](https://context7.com) — up-to-date library documentation | HTTP | none |
| [World Bank Data360](https://worldbank.github.io/data360-mcp/) — development indicators, metadata, time series | HTTP | none |
| [Tavily](https://app.tavily.com) — web search, extract, crawl | HTTP | `TAVILY_API_KEY` (free tier) |
| [Brave Search](https://brave.com/search/api/) — web, news, image, local | stdio (`npx`) | `BRAVE_API_KEY` (free tier) |
| [Data Commons](https://docs.datacommons.org/mcp/) — public statistical knowledge graph | HTTP | `DATACOMMONS_API_KEY` (free key) |
| [Fetch](https://github.com/modelcontextprotocol/servers/tree/main/src/fetch) — a URL as markdown | stdio (`uvx`) | none |
| [Filesystem](https://github.com/modelcontextprotocol/servers/tree/main/src/filesystem) — files under a directory you name | stdio (`npx`) | none |

**OrionBelt Ontology Builder:** to ask the ontology open in the
[Ontology Builder](https://github.com/ralfbecher/orionbelt-ontology-builder),
start the app (1.34 or later) with its API and open it in the browser once,
then add its MCP server, which finds the running app by itself:

```bash
pip install "orionbelt-ontology-builder[api]>=1.34"
orionbelt-ontology-builder --api
```

```yaml
servers:
  - name: OrionBelt Ontology Builder
    command: orionbelt-ontology-builder-mcp
```

Its `sparql_query` results are kept for dashboards like any query's: a
CONSTRUCT's triples drawn as a graph, a SELECT as charts, KPI tiles or a
table. It can also change the ontology; each change is one step in the app's
undo history.

`${VAR}` in an `endpoint`, `headers`, `command`, `args` or `env` value is
replaced by that environment variable — or by the matching line in a `.env`.
So an API key is *named* in `mcp_servers.yaml` and *stored* in `.env`, and the
config file stays safe to commit. Keys that are not settings of this app are
fine there; `.env` is read for `${VAR}` as well as for the settings below.

`.env` is looked for beside `mcp_servers.yaml` and in the app root as well as
in the directory you launch from, so a config and its keys can travel together;
a real environment variable always wins over a file. The placeholder must be
exactly `${NAME}` with letters, digits and underscores — `${MY-KEY}`,
`${ KEY }` and `${KEY:-default}` are rejected rather than passed through as
literal text, and a variable that is not set anywhere is reported in the
servers panel rather than quietly sent as an empty string.

| | |
|---|---|
| File is searched for | `./mcp_servers.yaml`, then `<app root>/mcp_servers.yaml` |
| Override the path | `MCP_SERVERS_FILE` |
| Relationship to the env vars | **Added** to them — one new server is one entry |
| Repoint a built-in | Reuse its name (`OrionBelt Analytics`, `OrionBelt Semantic Layer`) — the file entry replaces it |
| Disable a built-in | Unset its environment variable; there is no `enabled:` field, and an entry still needs a working `endpoint` or `command` |
| Per-server switches | `sampling:` (default `false`), `skills:` and `instructions:` (both default `true`) |

Each entry needs exactly one of `endpoint` (a URL, or a directory plus
`module`) or `command` (plus optional `args`/`env`). Credentials go where the
transport can carry them: `headers:` on an HTTP endpoint, `env:` on a
subprocess. The wrong one for the transport is an error rather than a silently
ignored line — an unauthenticated server that reports itself connected is the
harder failure to spot. A malformed entry does not take the working servers
down with it: the servers panel shows what was rejected and why, and the other
entries still load.

Three switches decide how far a server reaches into the conversation.
`sampling: true` lets it call back into your LLM, so it is off unless you opt
in. `skills:` and `instructions:` are on: a server's skills cost one catalog
line each until one is used, and its instructions are text about its own tools
— the same footing as the tool descriptions it already sends. Set either to
`false` for a server whose instructions are long, or written for a different
client.

`env:` is additive: it is layered over the small set of variables an MCP
subprocess inherits by default (`PATH`, `HOME`, …), so naming one variable does
not take the rest away. That baseline is not the parent process's full
environment — a third-party server sees what you name plus the baseline, never
the rest of your keys.

The first launch of a `uvx` or `npx` server downloads it, which can outrun the
connection timeout; the server then connects normally on the next restart.

**Agent Skills (optional):**

A skill is a folder holding a `SKILL.md`, in the
[Agent Skills](https://agentskills.io) format:

```
skills/
  obml-modeling/
    SKILL.md
    references/
      measures.md
```

```markdown
---
name: obml-modeling
description: Build an OBML semantic model from a discovered schema. Use when the
  user asks for a semantic model, measures or metrics for their database.
---
# Building an OBML model

1. Call `get_obml_reference` before writing any YAML.
2. … For common measure patterns, read references/measures.md.
```

`name` must be lowercase letters, digits and single hyphens (at most 64
characters) and defaults to the folder's name; `description` is required, at
most 1024 characters, and is what the assistant reads to decide when the skill
applies — so say what it does *and* when to use it. Everything after the
frontmatter is loaded only when the skill is, so it can be as long as the task
needs; reference files are read one at a time, up to 256 KB each, and only
UTF-8 text.

| | |
|---|---|
| Searched for | `./skills`, then `<app root>/skills` — both are used |
| Override the path | `SKILLS_DIR` — one or more directories, separated like `PATH` |
| A directory that is itself a skill | Counts as one, so `SKILLS_DIR` can point straight at a skill folder |
| From MCP servers | Every connected server publishing `skill://<name>/SKILL.md`, unless its entry says `skills: false` |
| Same name twice | The first one found is used — local folders before servers, servers in configured order; the other is reported |
| Picked up | On the next session start, model switch or reconnect — no restart needed |
| Switch one off | Untick it under **Skills**, right of **Upload** below the message box. Remembered per browser; to remove it for everyone, move its folder away, or set `skills: false` on its server |

A `SKILL.md` that cannot be used — no frontmatter, no description, a malformed
name — is listed in the greeting with the reason, and the other skills still
load. A server's skills are read over its MCP connection: the model sees a
server's `skill://` URIs and a local folder's paths through the same two
tools, and a copy of a server's skill in a local folder replaces it.

**System Prompt (optional):**

```bash
# Override the prompt file (defaults to the system_prompt.md inside the package)
# SYSTEM_PROMPT_FILE=~/my_custom_prompt.md
```

#### All settings

Every setting, with its default. All are read from the environment or a `.env`
file; see [`.env.example`](./.env.example) for a copyable starting point.

**LLM providers**

| Variable | Default | Purpose |
|---|---|---|
| `DEFAULT_PROVIDER` | `openrouter` | Provider selected on startup: `openrouter`, `mlx`, `ollama`, `anthropic`, `openai` |
| `DEFAULT_MODEL` | _(empty)_ | Model selected on startup; falls back to the provider default below |
| `OPENROUTER_API_KEY` | _(empty)_ | OpenRouter credential |
| `OPENROUTER_DEFAULT_MODEL` | `anthropic/claude-sonnet-4-5` | Model used when the provider is OpenRouter |
| `ANTHROPIC_API_KEY` | _(empty)_ | Anthropic credential, bypassing OpenRouter |
| `ANTHROPIC_DEFAULT_MODEL` | `claude-sonnet-4-6` | Model used when the provider is Anthropic |
| `OPENAI_API_KEY` | _(empty)_ | OpenAI credential, bypassing OpenRouter |
| `OPENAI_DEFAULT_MODEL` | `gpt-4o` | Model used when the provider is OpenAI |
| `MLX_BASE_URL` | `http://localhost:8000/v1` | Where `mlx-openai-server` is listening |
| `MLX_DEFAULT_MODEL` | `mlx-community/Qwen2.5-14B-Instruct-4bit` | Model used when the provider is MLX |
| `OLLAMA_BASE_URL` | `http://localhost:11434/v1` | Where Ollama is listening |
| `OLLAMA_DEFAULT_MODEL` | `qwen2.5:14b` | Model used when the provider is Ollama |

**MCP servers**

| Variable | Default | Purpose |
|---|---|---|
| `ANALYTICS_SERVER_DIR` | _(empty)_ | OrionBelt Analytics: a local directory (stdio) or an HTTP(S) URL. Empty disables it |
| `SEMANTIC_LAYER_SERVER_DIR` | _(empty)_ | OrionBelt Semantic Layer, same forms |
| `ANALYTICS_SERVER_AUTH` | _(empty)_ | `user` to send each request to OrionBelt Analytics with the signed-in user's access token, which its `MCP_AUTH=jwt` checks. Its connections with `DB_<NAME>_AUTH=user` then query as that user. Needs sign-in and an HTTP(S) URL; see [Acting as the signed-in user](#acting-as-the-signed-in-user) |
| `SEMANTIC_LAYER_SERVER_AUTH` | _(empty)_ | The same for OrionBelt Semantic Layer |
| `ANALYTICS_SERVER_SCOPE` | _(empty)_ | With `ANALYTICS_SERVER_AUTH=user`: send a token for this scope alone, asked for with the sign-in's refresh token, instead of the sign-in's own; see [A token per server](#a-token-per-server) |
| `SEMANTIC_LAYER_SERVER_SCOPE` | _(empty)_ | The same for OrionBelt Semantic Layer |
| `MCP_SERVERS_FILE` | _(empty)_ | YAML file declaring any other servers. When empty, `mcp_servers.yaml` is searched for in the working directory, then the app root |
| `MCP_ALLOW_SAMPLING` | `true` | Whether servers may make LLM calls back through this client, answered with the default model. Set `false` as a cost/privacy kill switch |
| `MCP_ALLOW_ELICITATION` | `true` | Whether servers may ask the user for input mid tool call (form or URL mode). Set `false` and servers are told the client cannot be asked |
| `MCP_ELICITATION_TIMEOUT_SECONDS` | `120` | How long an elicitation prompt waits for the user before it counts as cancelled. Counts against `TOOL_CALL_TIMEOUT_SECONDS` |

**Behaviour**

| Variable | Default | Purpose |
|---|---|---|
| `SYSTEM_PROMPT_FILE` | _(empty)_ | Prompt file to load; defaults to the `system_prompt.md` shipped in the package |
| `SKILLS_DIR` | _(empty)_ | Directories of Agent Skills, separated like `PATH`. When empty, `skills/` in the working directory and in the app root are used |
| `PERSPECTIVE_CDN_URL` | `https://cdn.jsdelivr.net/npm` | Where the browser loads Perspective, and vis-network for graphs, from for dashboards of query results. A mirror must keep the npm layout, `@perspective-dev/<package>@<version>/` and `vis-network@<version>/` |
| `TOOL_CALL_TIMEOUT_SECONDS` | `300` | Budget for the whole tool-call phase of one agent turn, including any sampling round-trips |
| `MCP_REQUEST_TIMEOUT_SECONDS` | `300` | Per-request MCP transport timeout. Must be at least as large as your slowest single tool call |

**Sign-in** (off unless `OIDC_ISSUER` is set; see [Sign-in (SSO)](#sign-in-sso)):

| Variable | Default | Purpose |
|---|---|---|
| `OIDC_ISSUER` | _(empty)_ | The identity provider, exactly as its tokens name it (a trailing slash counts). Setting it turns sign-in on |
| `OIDC_CLIENT_ID` | _(empty)_ | This app's client at the IdP |
| `OIDC_CLIENT_SECRET` | _(empty)_ | Its secret. Set this or the file below, not both |
| `OIDC_CLIENT_SECRET_FILE` | _(empty)_ | A file holding the secret, read on each use, so a rotated secret is picked up without a restart |
| `OIDC_CLIENT_AUTH` | `client_secret_post` | How the secret is presented to the IdP: `client_secret_post` (request body) or `client_secret_basic` (HTTP Basic), as the client is registered. Okta registers clients for Basic by default |
| `OIDC_SCOPES` | `openid profile email` | Scopes asked for at sign-in. Must include `openid`; add `offline_access` for a refresh token that outlives the IdP's session (required on Entra ID) |
| `OIDC_PROVIDER_NAME` | `SSO` | The login button reads "Continue with" this name, and it is part of the redirect URI: `<CHAINLIT_URL>/auth/oauth/<name>/callback` |
| `OIDC_ALLOWED_ROLES` | _(empty)_ | Comma-separated roles or groups; a user needs one of them. Empty admits everyone the IdP signs in |
| `OIDC_ROLE_CLAIMS` | `roles,groups,realm_access.roles` | Claims holding roles and groups, read from the ID token and from the access token when it is a JWT the IdP signed. A dot reaches into an object |
| `OIDC_USER_CLAIMS` | `preferred_username,email,sub` | Claims naming the user, first present wins. An email the IdP marks unverified is skipped |

**App root** (not a `Settings` field — read by Chainlit and the launcher):

| Variable | Default | Purpose |
|---|---|---|
| `CHAINLIT_APP_ROOT` | `~/.orionbelt-chat` | Where `public/`, `chainlit.md`, `.chainlit/config.toml` are seeded and runtime state is written |
| `ORIONBELT_CHAT_HOME` | _(unset)_ | Alternative spelling of the same thing, used when `CHAINLIT_APP_ROOT` is unset |

### Run

```bash
uv run orionbelt-chat --watch
```

Open **http://localhost:8080** in your browser.

`orionbelt-chat` is a thin wrapper around `chainlit run` — every Chainlit flag
(`--port`, `--host`, `--headless`, `-w`) passes straight through. It also seeds
a writable *app root* with the UI assets the package ships, because Chainlit
resolves `public/`, `chainlit.md` and `.chainlit/config.toml` relative to that
directory and writes runtime state (`.files/`) into it:

| | |
|---|---|
| Default app root | `~/.orionbelt-chat` |
| Override | `CHAINLIT_APP_ROOT` or `ORIONBELT_CHAT_HOME` |
| Refreshed each launch | `public/` (versioned UI assets) |
| Updated on upgrade, unless you edited it | `chainlit.md` (the Readme panel) |
| Created once, then yours to edit | `.chainlit/config.toml` |

An edited `chainlit.md` is kept, and the launcher says so each time it starts.
To replace it with the copy the installed version ships, start with
`orionbelt-chat --refresh-readme` (or `uv run orionbelt-chat --refresh-readme`).
This overwrites your edits to that file and leaves `.chainlit/config.toml`
alone.

### Install from PyPI

To run the client without cloning the repo:

```bash
uv tool install orionbelt-chat     # or: pipx install orionbelt-chat
orionbelt-chat
```

Configuration is read from the environment, so put your keys in the shell or in
a `.env` file in the directory you launch from — see [Configuration](#configuration).

### Run with Docker

The app ships with a `Dockerfile` and `docker-compose.yml` so you can run it
without a local Python/uv toolchain.

**Using Docker Compose (recommended):**

```bash
# Configure your API keys first
cp .env.example .env   # then edit .env

docker compose up --build
```

**Using plain Docker:**

```bash
docker build -t orionbelt-chat .
docker run --rm -p 8080:8080 --env-file .env orionbelt-chat
```

**Adding skills:** the image's app root is `/app/runtime`, so mount a skills
directory at `/app/runtime/skills` (read-only is enough):

```bash
docker run --rm -p 8080:8080 --env-file .env \
  -v "$PWD/skills:/app/runtime/skills:ro" orionbelt-chat
```

**Using the published image from Docker Hub:**

```bash
docker run --rm -p 8080:8080 --env-file .env ralforion/orionbelt-chat:latest
```

Open **http://localhost:8080** in your browser. Configuration is read from the
environment (see `.env.example`); pass it via `--env-file .env` or individual
`-e KEY=value` flags.

## Sign-in (SSO)

Off by default: the chat opens for anyone who can reach it. Set `OIDC_ISSUER`
and every user signs in with your identity provider first. It works with any
OpenID Connect provider that publishes a discovery document; it is tested
against Keycloak.

### Keycloak

1. **Create a client** in the realm: *Client authentication* on (a confidential
   client) and *Standard flow* on. Its *Valid redirect URI* is the chat's URL
   followed by `/auth/oauth/SSO/callback`, e.g.
   `https://chat.example.com/auth/oauth/SSO/callback` (`SSO` is
   `OIDC_PROVIDER_NAME`).
2. **Copy the client secret** from the client's *Credentials* tab.
3. **Configure the chat:**

   ```bash
   CHAINLIT_AUTH_SECRET=...                 # signs session cookies; make one with: uv run chainlit create-secret
   CHAINLIT_URL=https://chat.example.com    # behind a proxy: the URL users see, used for the redirect URI
   OIDC_ISSUER=https://keycloak.example.com/realms/analytics
   OIDC_CLIENT_ID=orionbelt-chat
   OIDC_CLIENT_SECRET_FILE=/run/secrets/orionbelt-chat-client-secret
   OIDC_ALLOWED_ROLES=analyst,admin         # realm roles; leave empty to admit every user of the realm
   ```

Realm roles need no mapper: Keycloak puts them in the access token's
`realm_access.roles`, which is read by default. For groups, add a *Group
Membership* mapper to the client with the token claim name `groups`. With *Full
group path* on, the values look like `/analysts`, and `OIDC_ALLOWED_ROLES`
names them that way.

The chat refuses to start when the sign-in settings cannot work (no client
secret, no `openid` scope, no `CHAINLIT_AUTH_SECRET`). If the identity provider
is not up yet, the chat starts anyway and keeps trying to reach it. Until it
does, the login button answers 503.

### How a sign-in behaves

- **It lasts as long as the identity provider says.** Chainlit's session
  cookie is valid for 15 days, but the chat checks the sign-in on every request
  Chainlit authenticates (each HTTP route and each websocket connection), at
  every new chat and at every message. It renews the user's access token as it
  expires and stops the session once the IdP refuses: a user disabled or signed
  out in Keycloak is stopped at their first request after the current access
  token is due for renewal (Keycloak's default lifetime is 5 minutes).
  Keycloak's *SSO Session Idle* and *SSO Session Max* set how long a sign-in
  lasts; add `offline_access` to `OIDC_SCOPES` for sign-ins that outlive them.
- **Roles are checked again at every renewal**, from the tokens that renewal
  brings: the access token, and a new ID token if the IdP sends one. Roles
  from the ID token issued at sign-in do not carry over. With
  `OIDC_ALLOWED_ROLES` set, a user whose last allowed role is taken away at the
  IdP is stopped at the next renewal, as if they had been signed out. So is a
  user whose allowed role appears only in the ID token, if the IdP sends no new
  ID token on renewal. Keycloak's realm roles are in the access token, so this
  does not affect them.
- **Tokens never reach the browser.** The session cookie is signed but not
  encrypted, so it carries only a random handle to the sign-in, which the chat
  holds in memory.
- **Signing out ends the sign-in on the server** and revokes its tokens at the
  IdP. A copy of the session cookie kept from before is refused from then on.
  If the chat is the only client in the user's Keycloak session, that ends the
  session too, and the next sign-in asks for the password again.
- **A restart signs everyone out.** Sign-ins live in the chat's memory, so after
  a restart or redeploy users sign in again. Several replicas behind a load
  balancer need sticky sessions, as Chainlit's websocket does anyway.
- **A user without an allowed role** sees "Sign in failed". The reason is in the
  chat's log, and their tokens are revoked.
- **When the IdP cannot be reached**, a session whose token is still valid goes
  on. Once the token has expired the chat waits for the IdP rather than letting
  the session continue unchecked. If a renewal gets new tokens but cannot fetch
  the IdP's signing keys to check them, the new tokens are held unused until
  they can be checked. The sign-in survives the outage, and signing out revokes
  the held tokens too.

### Other providers

Set `OIDC_ISSUER` to the issuer the provider's tokens carry:
`https://login.microsoftonline.com/<tenant-id>/v2.0` for Entra ID,
`https://<domain>/oauth2/<server-id>` for an Okta authorization server, or
`https://<tenant>.auth0.com/` for Auth0 (with the trailing slash). On Entra
ID, add `offline_access` to `OIDC_SCOPES`, or no refresh token is issued and
every sign-in ends with its first access token. Entra puts app roles in the ID
token's `roles` claim, which is read by default. An Okta client is registered
for HTTP Basic unless set otherwise, so set
`OIDC_CLIENT_AUTH=client_secret_basic` there.

### Acting as the signed-in user

With sign-in on, an MCP server can receive the signed-in user's access token
instead of a shared key, so it works as that user. The OrionBelt Semantic Layer
MCP server does this in its user mode (`MCP_AUTH_MODE=oidc_user`): it exchanges
the token for one for OrionBelt, which applies the user's own scopes and, for a
data source that logs in as the user, their warehouse grants.

OrionBelt Analytics checks the token with `MCP_AUTH=jwt`, so only signed-in
users reach it and each user's sessions stay apart. A Databricks, Snowflake or
BigQuery connection set to `DB_<NAME>_AUTH=user` then queries as that user:
the server exchanges the token for a warehouse token, so the warehouse applies
the user's own grants, and the user gets their own runtime and workspace for
it. Every other connection keeps the server's configured login, shared by all
users.

1. **Point the chat at the server over HTTP and mark it:**

   ```bash
   SEMANTIC_LAYER_SERVER_DIR=https://obsl-mcp.example.com/mcp
   SEMANTIC_LAYER_SERVER_AUTH=user
   ```

   Any other server takes `auth: user` in `mcp_servers.yaml`.
2. **Put the server in the token's audience.** Keycloak issues the chat's
   access token for the chat's own client, so on that client's dedicated
   scope add an *Audience* mapper whose *Included Custom Audience* is the
   audience the server checks: the Semantic Layer MCP server's `MCP_AUDIENCE`
   (its `MCP_RESOURCE_URL` unless set), or Analytics' `MCP_AUTH_AUDIENCE`.
   Add one mapper per server.
3. **Set the server up for the same realm**, as its own documentation
   describes: [OrionBelt Semantic Layer MCP](https://github.com/ralforion/orionbelt-semantic-layer-mcp#authentication-to-the-api),
   [OrionBelt Analytics](https://github.com/ralforion/orionbelt-analytics/blob/main/docs/configuration.md#authentication)
   and its [warehouse single sign-on](https://github.com/ralforion/orionbelt-analytics/blob/main/docs/warehouse-sso.md).

How it behaves:

- **Only the servers marked `auth: user` get the token.** Every other server
  keeps its own headers and never sees it. The chat refuses `auth: user` for a
  server it launches itself (stdio has no request to carry a token), next to
  an `Authorization` header, or with sign-in off.
- **Every request carries a current token.** The token is asked for per
  request, not once at connect, so a long chat keeps working as it is renewed.
  A sign-in that ends in the middle of an answer stops the tool call, and the
  chat asks the user to sign in again.
- **One token serves all of them, unless a server has a scope.** Without one,
  every `auth: user` server gets the sign-in's own token, so its audiences
  have to name all of them, and should name nothing else: each of those
  servers could present it to the others. A server with a scope gets a token
  of its own, below.
- **A server that refuses the token** (most often an audience it does not
  accept) fails to connect with a 401, shown in the server list at the start
  of the chat.
- **When the identity provider wants the user back.** A data source can need
  more than the sign-in holds: multi-factor authentication, an access policy
  or a consent, which only the provider's sign-in page can give. The servers
  say so (`DATA_SOURCE_SIGN_IN_INTERACTION_REQUIRED`, or the provider's own
  `interaction_required` / `consent_required`). The chat then stops the
  answer and cancels any other tool still running, since retrying cannot
  help, and offers a **Sign in again** link. It
  ends the current sign-in and goes through the provider's page
  (`prompt=login`, or `prompt=consent`), passing on Entra ID's claims
  challenge when the server sent one. The link works once, for ten minutes,
  and only in the browser it was shown in.

#### A token per server

Give a server a scope, and it gets a token for that scope alone: the chat asks
the identity provider for it with the sign-in's refresh token (RFC 6749 §6)
and renews it the same way.

```bash
ANALYTICS_SERVER_SCOPE=oba
SEMANTIC_LAYER_SERVER_SCOPE=obsl
```

Any other server takes `scope:` next to `auth: user` in `mcp_servers.yaml`.
Each server then holds a token only it accepts. This is also how Entra ID,
which issues a token for one API at a time, serves more than one server.

- **Keycloak:** for each server, create a client scope with an *Audience*
  mapper for the audience that server checks (as in step 2), and add it to the
  chat's client as an **Optional** client scope; a Default one would put its
  audience in every token. List them all in `OIDC_SCOPES`
  (`openid profile email oba obsl`): a refresh can narrow what the sign-in was
  granted, never widen it. The mappers of step 2 are then not needed.
- **Entra ID:** the scope is the API's (`api://<app>/mcp.access`). Add
  `offline_access` to `OIDC_SCOPES`, and give the chat's app registration that
  API permission with admin consent, since no sign-in page is shown to ask the
  user for it.

The sign-in's own token is still renewed first, so each renewal goes on
checking the user's roles. A scope the identity provider refuses
(`invalid_scope`, a missing consent) fails only the server that needs it, with
the provider's reason in the server list; the sign-in and the other servers
carry on.

## Usage Examples

**Connect to database:**

```
Connect to my PostgreSQL database at localhost
```

**Schema analysis:**

```
Analyze the schema and show me all tables with their relationships
```

**Dashboards:**

```
How did revenue and orders develop by region over 2024? Visualize it.
```

**Change a dashboard:**

```
Make the orders chart a bar chart of totals per region, and limit the revenue chart to EU and US
```

**Graph an ontology** (OrionBelt Ontology Builder):

```
Using SPARQL on the ontology open in the Ontology Builder, show me which toppings each named pizza has, as a graph linking pizzas to their toppings
```

```
Show the subclass hierarchy under PizzaTopping as a graph, next to a bar chart of how many direct subclasses each topping category has
```

**Download an ontology:**

```
Generate an ontology for the schema and download it as Turtle
```

**Explore semantic models:**

```
What OBML models are available in the semantic layer?
```

**Generate OBML model:**

```
Create an OBML model for customer analytics with metrics for revenue, order count, and average order value
```

## Architecture

<p align="center">
  <img src="https://raw.githubusercontent.com/ralforion/orionbelt-chat/main/assets/architecture.png" alt="OrionBelt Chat Architecture" width="800">
</p>

```
┌──────────────────────────────────────────────────────────────┐
│          OrionBelt Chat (Chainlit + Pydantic AI)             │
│                                                              │
│  ┌──────────┐         ┌──────────────────────────────────┐   │
│  │  Chat UI │         │  Pydantic AI Agent + MCP Client  │   │
│  │          │────────>│  - Multi-turn context            │   │
│  │ Chainlit │         │  - Streaming events              │   │
│  │  2.10+   │         │  - Tool orchestration            │   │
│  └──────────┘         └──────────────────────────────────┘   │
└──────────────────────────────────────────────────────────────┘
         │                      │
         │                      ├──> orionbelt-analytics (MCP stdio or HTTP)
         │                      │    - Schema analysis
         │                      │    - Ontology generation & download
         │                      │    - SQL execution
         │                      │    - Interactive Plotly charts
         │                      │
         │                      ├──> orionbelt-semantic-layer (MCP stdio or HTTP)
         │                      │    - OBML model management
         │                      │    - Semantic query compilation
         │                      │    - Guaranteed-correct SQL
         │                      │
         │                      └──> orionbelt-ontology-builder (MCP stdio or HTTP,
         │                           the running app on the same machine)
         │                           - SPARQL over the ontology open in the app
         │                           - Find, describe and check entities
         │                           - Edits, each one undo step in the app
         │
         └──> LLM Provider (OpenRouter/MLX/Ollama/Anthropic/OpenAI)
```

**Key Components:**

- **Chainlit 2.10+** - Chat UI framework with streaming, steps, and settings
- **Pydantic AI 2.10+** - Agent framework with node-by-node iteration (`agent.iter()`)
- **MCP Transport** - Stdio (local subprocess) or Streamable HTTP (remote) per server
- **Dashboards** - Tabular tool results kept per chat by the MCP `process_tool_call` hook; the `show_dashboard` tool lays out Perspective views, or vis-network graphs, over them, validated against the kept columns, and Chainlit's side pane draws them (`orionbelt_chat/dashboards.py`, `public/elements/Dashboard.jsx`)
- **Chart Renderer** - Native Plotly rendering from FastMCP Apps `ui://` resources
- **Mermaid Renderer** - Client-side diagram rendering via Mermaid.js CDN
- **File Downloads** - Auto-detect downloadable content (TTL, JSON, CSV, SQL) in tool results
- **File Uploads** - Session registry for uploaded models/ontologies; `@upload:` handles are expanded into tool arguments via pydantic-ai's `process_tool_call` hook
- **Agent Skills** - `SKILL.md` folders and servers' `skill://` resources exposed as a function toolset whose instructions carry the skill catalog; `load_skill` and `read_skill_file` read the rest on demand, confined to each skill
- **Server instructions** - Each connected server's initialization instructions, collected after the handshake and sent as agent instructions under the server's name

## Development

```bash
# Install dev dependencies
uv sync --group dev

# Run tests (when available)
uv run pytest

# Format code
uv run ruff format

# Lint
uv run ruff check --fix

# After editing a workflow (see below)
./scripts/check-action-pins.sh
```

Every GitHub Action the workflows use is pinned to a commit SHA rather than a
version tag, because a tag is a movable label and its owner can repoint it at
new code at any time. A SHA is unreadable, though, so the `# vX.Y.Z` comment
beside it is the only part a reviewer actually reads, and nothing makes the two
agree. That gap is what `./scripts/check-action-pins.sh` closes: it resolves
each comment's tag upstream and fails when the SHA pinned in the workflow is
not the commit that tag names, so a hash quietly swapped for one from a fork
stops looking like a routine Dependabot bump. It also rejects any Action that
is not SHA-pinned, any owner outside the script's `ALLOWED_OWNERS` allowlist,
and any container action not pinned by digest, since an image tag such as
`:latest` moves just as a git tag does.

The comments must name exact patch releases. A major tag such as `v7` moves
with every upstream release, so checking against it would turn CI red the
moment `v7.0.2` ships, for a pin that is still perfectly good. CI runs the
check in its `pins` job, and the three publishing workflows run it as their
first step after checkout, so no tag can publish a release, a wheel or an image
built by steps whose pins were never checked. The privileged `publish` jobs in
`release.yml` and `pypi-publish.yml` need no copy of their own: they cannot
start until the job that ran the check has passed, so their actions are
verified before they exist as running code. `--offline` skips the upstream
lookups when you have no network, checking only the SHA and comment format.

To bump an Action, resolve the release you want and paste both halves:

```bash
git ls-remote https://github.com/actions/checkout 'refs/tags/v7.0.1^{}'
```

## Provider Details

### OpenRouter

- **Access**: 300+ models via single API
- **Reliability**: Best tool-calling support across vendors
- **Recommended models**:
  - `anthropic/claude-sonnet-4-5` - Best balance of speed and reasoning
  - `anthropic/claude-opus-4-5` - Maximum intelligence
  - `google/gemini-2.5-pro` - Fast and cost-effective
- **Setup**: Get API key at [openrouter.ai](https://openrouter.ai)

### Anthropic (direct)

- **Access**: Direct API, no intermediary
- **Available models**:
  - `claude-sonnet-4-6` - Fast, excellent tool use (default)
  - `claude-opus-4-6` - Maximum intelligence
  - `claude-haiku-4-5-20251001` - Fastest, lowest cost
- **Setup**: Get API key at [console.anthropic.com](https://console.anthropic.com)

### OpenAI (direct)

- **Access**: Direct API, no intermediary
- **Available models**:
  - `gpt-4o` - Best balance (default)
  - `gpt-4o-mini` - Fast and cost-effective
  - `o3-mini` - Reasoning model
- **Setup**: Get API key at [platform.openai.com](https://platform.openai.com)

### MLX (Apple Silicon)

- **Platform**: Mac with Apple Silicon (M1/M2/M3/M4)
- **Requirements**: `mlx-openai-server`
- **Recommended models**:
  - `mlx-community/Qwen2.5-14B-Instruct-4bit` - Excellent tool use
  - `mlx-community/Qwen2.5-32B-Instruct-4bit` - Better reasoning (requires 32GB+ RAM)
- **Setup**: Install with `pip install mlx-openai-server`
- **Notes**: Must use `--enable-auto-tool-choice` flag for tool calling

### Ollama

- **Platform**: Cross-platform (Mac/Linux/Windows)
- **Ease of use**: Simplest local setup
- **Recommended models**:
  - `qwen2.5:14b` - Good balance of speed and accuracy
  - `qwen2.5:32b` - Better reasoning (requires 32GB+ RAM)
- **Setup**: Download from [ollama.com](https://ollama.com)
- **Notes**: Built-in tool calling support with instruct models

## Troubleshooting

### MCP servers not connecting

**Symptom:** Status message shows "Failed to connect" for one or more servers

The app starts even when some servers are unreachable — it will show which connected and which failed. If a session drops mid-conversation, the app automatically reconnects.

**Solutions:**

- Ensure `ANALYTICS_SERVER_DIR` and `SEMANTIC_LAYER_SERVER_DIR` point to correct paths
- For local (stdio): check that repos have dependencies installed (`uv sync`)
- For remote (HTTP): verify the URL is reachable and the server is running
- Verify MCP servers can start independently (`uv run server.py`)
- OrionBelt Ontology Builder: start the app with `--api` and open it in the browser once. Its MCP server finds the running app through `~/.orionbelt_ontology_builder/api.json`, so it runs as the same user on the same machine; a chat running in Docker cannot reach it

### Charts not rendering

**Symptom:** Charts don't appear after generate_chart tool call

**Solutions:**

- Verify `orionbelt-analytics` has MCP Apps support (v1.2.0+)
- Check server logs for `Chart URI detected` and `Plotly JSON extracted` messages
- Ensure the analytics server returns a `ui://` resource URI in the tool result
- Verify the resource content contains parseable Plotly figure data

### MLX model not calling tools

**Symptom:** Model ignores tools and tries to answer directly

**Solutions:**

- Ensure `--enable-auto-tool-choice` flag is set when starting mlx-openai-server
- Use an instruct-tuned model (with `-Instruct` suffix)
- Try a different model (Qwen2.5 series has best tool support)
- Check mlx-openai-server logs for errors

### Streaming stops or hangs

**Symptom:** Response stops mid-generation or "Thinking" indicator stays visible

**Solutions:**

- Press **Escape** or click the stop button to cancel, then retry
- Check MCP server logs for errors
- Verify tool calls are completing successfully (expand steps in the UI)
- Increase timeout settings if using slow local models
- Check the server console for detailed logs (each node transition is logged)

## AI Transparency

OrionBelt Chat is an AI system, and meets both transparency obligations of
**Article 50 of the EU AI Act** out of the box. Full reasoning, including who
carries responsibility when you self-host, is in [docs/AI_ACT.md](./docs/AI_ACT.md).

### Art. 50(1) — you are told it is an AI

- **UI chrome** — the assistant is named "OrionBelt Chat – AI Assistant"
  (`orionbelt_chat/chainlit_config.toml`, `orionbelt_chat/public/header.js`)
- **Welcome screen** — the notice in [`chainlit.md`](./orionbelt_chat/chainlit.md)
- **First interaction** — a message sent at the start of every session, before
  any agent work, so it appears even when the agent or its MCP servers fail to
  start (`AI_DISCLOSURE` in [`app.py`](./orionbelt_chat/app.py))

### Art. 50(2) — generated output is marked

Every channel by which content leaves the app carries a machine-readable
provenance record built in
[`orionbelt_chat/provenance.py`](./orionbelt_chat/provenance.py), using the
IPTC `digitalSourceType` term `trainedAlgorithmicMedia`:

- **Downloads** — comment header for TTL/SPARQL/SQL/YAML/XML, a `_provenance`
  key for JSON, and the absolute PROV IRI `…prov#wasGeneratedBy` for JSON-LD,
  which expands correctly whatever form the document's `@context` takes
- **CSV/TSV** — an adjacent `.prov.json` sidecar, since a comment line would
  break strict parsers
- **Images** — an XMP packet embedded in the PNG, no extra dependency
- **Charts** — a Plotly `meta` block plus a visible caption, which is the only
  marking that survives the modebar's client-side PNG export
- **Rendered page** — `<meta name="ai-generated">` and `data-ai-generated`
  attributes on non-user steps

Marking is never applied where it would corrupt the payload, and C2PA signing
is left to deployers with their own certificate — no signing key ships here.

`tests/test_ai_disclosure.py` and `tests/test_ai_provenance.py` pin every
channel so a refactor cannot silently drop the marking.

## License

Copyright © 2026 [RALFORION d.o.o.](https://ralforion.com)

OrionBelt® is a trademark registered in the European Union (EUTM 019338987), owned by Ralf Becher and RALFORION d.o.o.

Licensed under the [Business Source License 1.1](https://github.com/ralforion/orionbelt-chat/blob/main/LICENSE) (SPDX: `BUSL-1.1`). You may use it for free, including in production and inside your company. Using it in production as part of a commercial product or service for others, including running it behind the scenes, requires a commercial license from RALFORION. Delivering what you make with it stays free, as long as OrionBelt Chat is not part of the delivery, the recipients do not use it themselves, for example by submitting requests or input for it to process, and the delivery is not made as part of an ongoing service, such as a subscription, data feed or API, that runs OrionBelt Chat to produce it. Services that help a client run it themselves stay free too. Each version converts to the Apache License 2.0 four years after its first public release; versions up to 1.10.0, released with a fixed Change Date, convert on 2030-04-05 at the latest.

Third-party works redistributed by OrionBelt Chat, and their terms, are listed in [THIRD_PARTY_NOTICES.md](https://github.com/ralforion/orionbelt-chat/blob/main/THIRD_PARTY_NOTICES.md).

By contributing to this project, you agree to the [Contributor License Agreement](https://github.com/ralforion/orionbelt-chat/blob/main/CLA.md). See [CONTRIBUTING.md](https://github.com/ralforion/orionbelt-chat/blob/main/CONTRIBUTING.md) for how to contribute.

The [licensing FAQ](https://ralforion.com/licensing.html) explains with examples what needs a commercial license, and the [trademark policy](https://ralforion.com/trademarks.html) how the OrionBelt and RALFORION names and logos may be used.

For commercial licensing inquiries, contact: licensing@ralforion.com

### Third-party dependencies

The published container image redistributes ~180 open-source packages, so their
attribution notices ship with it as `/app/THIRD_PARTY_NOTICES.md`. The same
file is committed here as
[`THIRD_PARTY_NOTICES.md`](./THIRD_PARTY_NOTICES.md), so the attribution is
readable without downloading anything, and CI fails if it drifts from what the
locked environment produces. It is generated, not written: regenerate it
rather than editing it. That file, plus a CycloneDX SBOM (`sbom.cdx.json`), is
attached to every GitHub Release; the image additionally carries an SBOM and
build-provenance attestation. The dependency tree is permissive apart from two
MPL-2.0 packages, `certifi` and `bidict` (MPL-2.0 is file-level copyleft, which
reaches those files rather than the program importing them), and carries no
GPL/LGPL/AGPL at all, so nothing there constrains the BUSL-1.1 terms above.

Attribution texts are read out of each installed distribution. Apache-2.0 names
no copyright holder, so the ~37 packages under it that ship no text of their own
point at a single verbatim copy in Appendix A rather than repeating ~10 KB each;
that alone halves the file. A package under any other licence that ships no text
gets a curated copy in [`scripts/license-overrides/`](./scripts/license-overrides),
taken verbatim from upstream, and the generator refuses to run until it has one.

The same run is also the licence gate: a dependency that is neither permissive
nor written up in `ACKNOWLEDGED` fails the build, so adding one is a decision
somebody records rather than something that arrives with a Dependabot bump.

Regenerate locally with (Linux only; see RELEASING.md for the container form):

```bash
uv sync --frozen --no-dev
.venv/bin/python scripts/third_party_notices.py
```

## Links

### OrionBelt Platform

- [**OrionBelt Analytics**](https://github.com/ralfbecher/orionbelt-analytics) - MCP server for database analysis and ontology generation
- [**OrionBelt Semantic Layer**](https://github.com/ralfbecher/orionbelt-semantic-layer) - MCP server for OBML models and semantic SQL compilation
- [**OrionBelt Ontology Builder**](https://github.com/ralfbecher/orionbelt-ontology-builder) - Visual ontology editor (Streamlit app), with an MCP server onto the ontology open in it

### Frameworks

- [**Chainlit**](https://docs.chainlit.io) - Chat UI framework
- [**Pydantic AI**](https://ai.pydantic.dev) - Agent framework with MCP support
- [**Model Context Protocol**](https://modelcontextprotocol.io) - Tool integration standard

### LLM Providers

- [**OpenRouter**](https://openrouter.ai) - Unified API for 300+ models
- [**MLX**](https://github.com/ml-explore/mlx) - Apple Silicon inference
- [**Ollama**](https://ollama.com) - Local LLM runtime

---

<p align="center">
  <a href="https://ralforion.com">
    <img src="https://raw.githubusercontent.com/ralforion/orionbelt-chat/main/assets/RALFORION_doo_Logo.png" alt="RALFORION d.o.o." width="200">
  </a>
</p>
