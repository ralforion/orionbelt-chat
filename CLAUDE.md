# CLAUDE.md

## Project

OrionBelt Chat — Chainlit + Pydantic AI chat client for OrionBelt Analytics & Semantic Layer MCP servers.

## Licensing

- Every code file (`.py`, `.sh`, `.jsx`, `.js`, `.css`, the Dockerfile)
  starts with an SPDX header, and CI's `reuse` job fails a new one without
  it. Add it with `uvx --from 'reuse[charset-normalizer]==6.2.0' reuse
  annotate --copyright "RALFORION d.o.o." --license BUSL-1.1 --exclude-year
  <file>`, then run `... reuse lint`
- Everything else (docs, data, images) is covered by `REUSE.toml`; a
  third-party file gets its own `override` table there, and a new logo file
  joins the `LicenseRef-RALFORION-Logo` table (logos are not under BUSL)
- A "Copyright" comment or string makes `reuse annotate --skip-existing` skip
  the file without an error: fence such text with `REUSE-IgnoreStart` /
  `REUSE-IgnoreEnd` (see the footer in `public/header.js`)
- In the Dockerfile the header goes below `# syntax=`, which BuildKit reads
  only as the first line
- `LICENSES/BUSL-1.1.txt` is a copy of `LICENSE`; CI checks they match
- `CLA.md` is byte-identical in every OrionBelt BUSL repo and to the Gist
  CLA Assistant shows for the `ralforion` organization: change it only
  together with the Gist and the other repos, since a changed text asks
  every contributor to sign again. `LICENSES/LicenseRef-RALFORION-Logo.txt`
  is byte-identical in every repo with logo files
- `LICENSE`'s parameters, `CONTRIBUTING.md` and the README's License
  section are shared with the other OrionBelt BUSL repos: only the product
  name, years and commands differ, so change them there too, not here
  alone. GitHub shows `main`'s README, so a change to the license
  wording is public at merge, not at release. PyPI shows the README too, so
  the License section's links are absolute URLs (Docker Hub gets only the
  README's first 25,000 bytes, which end before that section)

## Code Review

Code is reviewed with OpenAI Codex. Write clean, well-structured code that passes automated review.

## Git Workflow

- Never commit directly to main — always create feature/ or fix/ branches
- Version must be bumped in four places:
  - `pyproject.toml`, `orionbelt_chat/public/header.js` (`var VERSION =
    "vX.Y.Z"`) and the `README.md` badge — `release.yml` verifies these three
    against the tag and refuses to cut a release if they disagree
  - `uv.lock` — run `uv lock` after `pyproject.toml`; it pins the project's own
    version and CI's `uv sync --frozen` fails if it is stale
- A version bump also needs its `## [X.Y.Z] - date` section in `CHANGELOG.md`:
  `release.yml` publishes it as the GitHub Release notes, and CI fails the bump
  without one
- See [RELEASING.md](./RELEASING.md) for the full release procedure

## Layout

- Everything importable and shippable lives in `orionbelt_chat/` — including
  `app.py` and the UI assets (`public/`, `chainlit.md`, `chainlit_config.toml`,
  `system_prompt.md`), so the published wheel is self-contained
- Run it with the `orionbelt-chat` console script, not `chainlit run app.py`:
  the script seeds a writable app root before handing off to Chainlit

## MCP servers

- Server definitions live in `orionbelt_chat/mcp_config.py` as data
  (`ServerDef`), loaded from env vars plus an optional `mcp_servers.yaml`
  — do not add a hardcoded server back into `mcp_servers.py`
- `sampling: true` is a declaration, not a discovery: MCP gives the client
  no way to know a server issues `sampling/createMessage` calls

## Testing

- `tests/fake_mcp_server.py` is a real MCP server (FastMCP, stdio) launched
  as a subprocess by `tests/test_mcp_integration.py`, which drives a genuine
  agent run with `FunctionModel` — no API key, no network, so it runs in CI
- Use it to cover anything in the tool-call/tool-result path: that code sits
  deep inside `on_message` and shipped a live `AttributeError` once because
  nothing reached it

## Stack

- Python 3.11+, Chainlit, Pydantic AI
- MCP servers: orionbelt-analytics (stdio/HTTP), orionbelt-semantic-layer (HTTP)
- LLM providers: OpenRouter, MLX, Ollama, Anthropic, OpenAI
