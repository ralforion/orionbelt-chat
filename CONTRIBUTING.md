# Contributing to OrionBelt Chat

Thank you for your interest in contributing. OrionBelt Chat is owned and maintained by
RALFORION d.o.o. and licensed under the [Business Source License 1.1](LICENSE).

## Contributor License Agreement

Every contribution is made under the [Contributor License Agreement](CLA.md). Submitting a pull
request, issue, patch or other contribution means you agree to it, so please read it first. In
short: you keep the copyright in your work, and you grant RALFORION d.o.o. the right to use and
relicense it, including under the Business Source License, Apache License 2.0 or a commercial
license. If your employer has rights to what you write, make sure you are allowed to contribute it.

Pull requests are also signed explicitly. The CLA Assistant bot identifies the contributors from a
pull request's commits, not only whoever opened it, and posts one comment listing those who have not
signed yet, with a link to sign. Each signs once with their GitHub account, and that signature
covers their later pull requests to all OrionBelt repositories until the CLA text changes. A pull
request can be merged only when the CLA check passes, that is, when every contributor the bot
identifies has signed. A contribution made outside a pull request, such as a patch in an issue or by
email, is taken only after you have signed through CLA Assistant or confirmed the CLA in writing.

## Before you start

For anything bigger than a small fix, open an issue first and describe what you want to change,
so the approach is agreed before you write the code.

## Development setup

```bash
uv sync --extra dev               # dependencies, including the test tooling
uv run pytest                     # tests
uv run ruff check .               # lint
uv run ruff format .              # format
uv run mypy orionbelt_chat/       # type check
uvx --from 'reuse[charset-normalizer]==6.2.0' reuse lint  # every file states its license
```

## Pull requests

- Branch off `main` and keep one topic per pull request.
- `ruff check`, `ruff format`, `mypy` and `pytest` must pass, as must `reuse lint` and the
  third-party notices check; CI runs them on every pull request.
- Add tests for any change in behavior. A change in the tool-call or tool-result path gets one
  through `tests/fake_mcp_server.py`, a real MCP server the tests start without an API key.
- Start every new code file (`.py`, `.sh`, `.jsx`, `.js`, `.css`, Dockerfile) with an SPDX
  header like the others carry, naming the file's copyright holder: you, or your employer if it
  owns what you write. Only files written by or for RALFORION d.o.o. name RALFORION d.o.o.
  `uvx --from 'reuse[charset-normalizer]==6.2.0' reuse annotate --copyright "<copyright holder>"
  --license BUSL-1.1 --exclude-year <file>` writes the header; in the Dockerfile it goes by hand,
  below the `# syntax=` line. Third-party files and new file types go into `REUSE.toml`.
- Describe user-visible changes in [CHANGELOG.md](CHANGELOG.md) under `[Unreleased]`.
- A dependency change regenerates `THIRD_PARTY_NOTICES.md` on Linux; [RELEASING.md](RELEASING.md)
  has the command, and a container form for other systems. A dependency under a copyleft or
  unrecognised license fails CI until someone has reviewed it.
- After editing a workflow, run `./scripts/check-action-pins.sh`.

## Commercial licensing

For a commercial license, contact licensing@ralforion.com.
