# Changelog

All notable changes to OrionBelt Chat will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
Releases before 1.7.0 are described on the
[GitHub Releases page](https://github.com/ralforion/orionbelt-chat/releases).

## [Unreleased]

## [1.11.0] - 2026-12-07

### Upgrading from 1.10
- **New license terms.** 1.11.0 is the first version released under the
  revised BUSL-1.1 terms: it converts to the Apache License 2.0 four years
  after its first public release, and its Additional Use Grant defines when a
  commercial license is needed. 1.10.0 and earlier keep the terms they were
  released with. The entries under *Changed* say what changed. (#126, #128,
  #129)
- **The Readme panel is replaced, unless you edited it.** At its first
  launch, 1.11.0 replaces a `chainlit.md` that an earlier release put in the
  app root and nobody changed, so the Readme panel shows the corrected
  trademark notice. An edited copy is kept, and the launcher says so each time
  it starts. (#134)

### Added
- **REUSE compliance.** Every source file states its copyright and license in
  an SPDX header, and `REUSE.toml` covers the files that cannot carry one:
  docs, data, images, and the three upstream license texts in
  `scripts/license-overrides/`, which keep their own licenses. `LICENSES/`
  holds the license texts, `LICENSES/BUSL-1.1.txt` being a copy of the
  filled-in `LICENSE`. The RALFORION and OrionBelt logos are not under
  BUSL-1.1, and so do not convert to Apache-2.0: they are all rights
  reserved (`LicenseRef-RALFORION-Logo`). The wheel ships five of them, so
  its license is now `BUSL-1.1 AND LicenseRef-RALFORION-Logo`, and it carries
  that text beside `LICENSE`; `THIRD_PARTY_NOTICES.md` says so too. A `reuse`
  CI check keeps it all that way, and the sdist carries `REUSE.toml` and
  `LICENSES/` as well. The Dockerfile now declares
  `org.opencontainers.image.licenses=BUSL-1.1` for local and Compose builds;
  the published images already did. (#125)
- **Contributor License Agreement.** `CLA.md` states the terms every
  contribution is made under, and `CONTRIBUTING.md` explains them, along with
  the setup and the checks a pull request has to pass. The README's License
  section links both. (#126)

### Changed
- **The README links the licensing FAQ and the trademark policy.** The FAQ
  on ralforion.com explains with examples what needs a commercial license;
  the policy says how the OrionBelt and RALFORION names and logos may be
  used. `LICENSES/LicenseRef-RALFORION-Logo.txt` is the text every OrionBelt
  repository carries, which also names the logos in the packages and images
  built from the repository. (#131)
- **License terms: a Change Date for each version.** A version released after
  1.10.0 converts to the Apache License 2.0 four years after its first public
  release, instead of every version converting on one fixed date. 1.10.0 and
  earlier keep the terms they were released with, so they convert on
  2030-04-05 at the latest. The Licensed Work now reads "OrionBelt Chat (all
  versions)"; the Additional Use Grant changes as well, in #128. The README's
  License section says so, and no longer describes production use as allowed
  for internal or personal use only, which was narrower than the grant. (#126)
- **License terms: when a commercial license is needed.** The Additional Use
  Grant said only that OrionBelt Chat may not be embedded in a commercial
  product or provided as part of a commercial service, and left both open. It
  now defines a Commercial Offering: a product or service provided to third
  parties as part of a commercial activity, paid or free, that includes
  OrionBelt Chat, needs it to operate, or runs on it, even behind the scenes.
  It also lists what is not one: internal use, including by affiliates and
  contractors; deliverables made with it, when OrionBelt Chat is not part of
  the delivery, the recipients do not use it themselves, and no ongoing
  service, such as a subscription, data feed or API, runs OrionBelt Chat to
  produce it; professional services for a client's own use; products that only
  connect to a copy the customer runs; and infrastructure. The grant is
  phrased as a limit on production use, and the commercial license it calls
  for is for production use as part of a Commercial Offering, so it does not
  restrict what the license itself grants, such as redistribution, as the
  license's covenants require. The README's License section says the same in
  four sentences. 1.10.0 and earlier keep the grant they were released with.
  (#128, #129)
- **One Contributor License Agreement for every OrionBelt repository, signed
  through CLA Assistant.** CLA.md no longer names OrionBelt Chat: it is the
  text CLA Assistant shows for the whole `ralforion` organization, and once
  you have agreed to it, it applies to each contribution you make to any of
  these repositories. Pull requests are signed explicitly: the bot comments
  with the contributors who have not signed yet, each signs once with their
  GitHub account, and that signature covers later pull requests to all
  OrionBelt repositories until the text changes. A pull request is merged only
  when the CLA check passes, and a contribution made outside one, such as a
  patch in an issue or by email, is taken only after its author has signed or
  confirmed the CLA in writing. The terms also define "Project" and "Licensed
  Work", let you accept on behalf of your employer, cover communicating a
  contribution to the public in any manner and medium, add a consent to
  changes and to use without naming the author where moral rights cannot be
  waived, say that the licenses are granted without remuneration, and are
  governed by Croatian law. CONTRIBUTING.md describes the signing. (#130)

### Fixed
- **The trademark notice says where OrionBelt is registered and who owns
  it.** The README, the Readme panel and the page footer called OrionBelt "a
  registered trademark of RALFORION d.o.o.", but the mark is registered in the
  European Union only (EUTM 019338987), and the register lists two owners.
  The notice now says both, and it is the only place the registration sign
  appears: the README's title, the Readme panel's heading and the welcome
  message name OrionBelt without it. Existing installs get the corrected
  Readme panel at their next launch, unless their `chainlit.md` was edited.
  (#127)
- **The Readme panel follows upgrades, unless you edited it.** The launcher
  copied `chainlit.md` into the app root once and then left it alone, so no
  upgrade ever changed the Readme panel. It now replaces a copy that an
  earlier release put there and nobody changed. An edited copy is kept, and
  the launcher says so each time it starts: `orionbelt-chat --refresh-readme`
  replaces it too, overwriting the edits. `.chainlit/config.toml` is still
  created once and then left alone. Docker images were not affected, as their
  app root is not on a volume by default. (#134)

### Dependencies
- `pydantic-ai` 2.78.0 and `pydantic-settings` 2.16.4. (#133)

### Internal
- CI tooling: `astral-sh/setup-uv` 10.4.2. (#132)

## [1.10.0] - 2026-12-03

### Added
- **OrionBelt Ontology Builder over MCP.** Its MCP server (1.34 or later)
  joins with one `mcp_servers.yaml` entry, documented in the README and the
  example file. Its `sparql_query` results are kept for dashboards like any
  query's, and their typed cells are read as values: a count as a number to
  chart, an `xsd:date` or `xsd:dateTime` as a date, and a language-tagged or
  other literal as its text. (#123)
- **Graph views in dashboards.** `show_dashboard` takes a `Graph` view that
  draws a result as a network with
  [vis-network](https://visjs.github.io/vis-network/docs/network/): a SPARQL
  CONSTRUCT or DESCRIBE result's triples by default, or any two columns that
  name related things, with a third as the link label. Things are dots sized
  by their links, literals boxes of text, and the view's filter and sort
  apply. vis-network loads from `PERSPECTIVE_CDN_URL` the first time a graph
  opens. The whole graph stays in view as its layout settles and as the pane
  is resized, until the user zooms or drags. (#123)

### Fixed
- **The model's texts around a tool call are separate paragraphs.** What it
  wrote before and after a tool call ran together in its answer, as one
  sentence's end and the next one's start ("…the links.No results"); each
  now starts a paragraph of its own. (#123)

## [1.9.0] - 2026-12-02

### Added
- **Dashboards of query results, beside the chat.** A tool result that holds
  a table (OrionBelt Analytics `execute_sql_query`, OrionBelt Semantic Layer
  `execute_query`, or any server returning the same shapes) is kept for the
  chat under a `chat_result_id` the model sees. The new `show_dashboard` tool
  lays out views over those ids, and the chat draws them with
  [Perspective](https://perspective-dev.github.io) in a pane on the right,
  with every chart it ships (vertical and horizontal bars, line, area,
  scatter, X/Y line and scatter, heatmap, treemap, sunburst, OHLC and
  candlestick), KPI tiles, and tables or pivot tables, which the user can
  re-pivot, filter and restyle without another turn. The rows never pass through the model a second time, so a chart shows
  exactly what the query returned, and drawing one costs a few lines of JSON
  instead of every row. A card in the chat opens the dashboard again.
  Perspective loads in the browser from `PERSPECTIVE_CDN_URL` (jsDelivr by
  default; point it at a mirror for offline deployments). No Python
  dependency is added. (#120)
- **Change a dashboard in the chat or by hand, and both sides know.** Asked
  to change a dashboard, the model redraws it in place by its id (`d1`, ...),
  and its card in the chat follows. What the user changes in the pane is
  saved back: the dashboard reopens as they left it, and the model is told
  what it shows now with their next message. Each chart's title names the
  result it draws, "Orders by region (r2)". Under the dashboard each result's
  line shows its query on hover, and opens its rows, as the query returned
  them, in a data grid. (#120)

### Changed
- **The assistant charts with `show_dashboard`.** The system prompt and the
  tool's own instructions steer it away from OrionBelt Analytics'
  `generate_chart`, which needed every row passed through the model again;
  `generate_chart` is still there when a user asks for it, or for a static
  image. (#120)

### Fixed
- **The AI-generated caption names the version actually running.** It read
  the installed package metadata, which an editable or source install keeps
  from when it was installed, so a checkout updated to 1.8.0 still said
  v1.7.1 until its environment was synced. A source checkout (and the
  Docker image) now reads `pyproject.toml`; a wheel reads its own metadata.
  (#120)

### Dependencies
- `pydantic-ai` 2.76.0, `httpx` 0.29.0 and `pyyaml` 6.0.4. (#118)

### Internal
- Dev tooling: `types-pyyaml` 6.0.12.20261122. (#119)

## [1.8.0] - 2026-11-29

### Added
- **Sign-in with OpenID Connect (SSO).** Set `OIDC_ISSUER`, `OIDC_CLIENT_ID`
  and a client secret, and users sign in with Keycloak, Entra ID, Okta or any
  other OIDC provider before the chat opens. `OIDC_ALLOWED_ROLES` limits it to
  users holding one of the named roles or groups. Keycloak realm roles are
  read from `realm_access.roles` without any mapper. Off by default: without
  `OIDC_ISSUER` nothing changes. Tested end to end with Keycloak; what Entra
  ID and Okta do differently is covered by tests and by the README's notes
  on each. Sign-ins live in the chat's memory, so a restart signs everyone
  out, and several replicas need sticky sessions. See "Sign-in (SSO)" in the
  README. (#113)
- **The identity provider stays in charge of a sign-in.** Chainlit's session
  cookie lasts 15 days. The chat checks the sign-in on every request Chainlit
  authenticates (HTTP routes and websocket connections), at every new chat and
  at every message. It renews the access token as it expires and stops the
  session once the IdP refuses, or once the user no longer holds an allowed
  role. Roles are read from the tokens each renewal brings, never carried
  over from the sign-in's ID token. A user disabled, signed out or stripped
  of their role at the IdP no longer keeps access until the cookie runs out.
  New tokens that cannot be checked because the IdP's signing keys are out of
  reach are held unused until they can be, so a key outage does not end the
  sign-in. Signing out revokes the tokens at the IdP and ends the sign-in on
  the server, so a copy of the cookie kept from before is refused. (#113)
- **Tokens stay on the server.** The browser's session cookie, signed but not
  encrypted, carries only a random handle to the sign-in, never a token.
  Chainlit's built-in Azure provider puts the refresh token in that cookie,
  and its Keycloak provider keeps it on an object every login shares; neither
  is used. (#113)
- **The client secret can go over HTTP Basic.** `OIDC_CLIENT_AUTH` is
  `client_secret_post` (the default) or `client_secret_basic`, as the client
  is registered at the identity provider; Okta registers clients for Basic by
  default. (#113)
- **MCP servers can act as the signed-in user.** With sign-in on, a server
  marked `auth: user` in `mcp_servers.yaml`, or a built-in one with
  `SEMANTIC_LAYER_SERVER_AUTH=user` / `ANALYTICS_SERVER_AUTH=user`, gets the
  user's access token as the bearer token of every request. The OrionBelt
  Semantic Layer MCP server in `MCP_AUTH_MODE=oidc_user` then works as that
  user end to end, down to the warehouse; so do OrionBelt Analytics'
  connections with `DB_<NAME>_AUTH=user` (2.5.0). The token is fetched per
  request, so it keeps being renewed in a long chat, and no server without
  `auth: user` ever sees it. A sign-in that ends in the middle of an answer
  stops the tool call with "sign in again" instead of a reconnect loop. See
  "Acting as the signed-in user" in the README. (#114)
- **A token per MCP server.** `scope:` next to `auth: user` in
  `mcp_servers.yaml`, or `ANALYTICS_SERVER_SCOPE` /
  `SEMANTIC_LAYER_SERVER_SCOPE`, sends that server a token for the scope
  alone instead of the sign-in's own. The chat asks for it with the sign-in's
  refresh token and renews it the same way, so each server holds a token
  only it accepts. Entra ID, which issues a token for one API at a time, can
  now serve more than one server; on Keycloak each scope is an optional
  client scope with an Audience mapper. A scope the identity provider
  refuses fails only the server that needs it, and the server list names
  the reason. A sign-in problem at connect is shown there as what to do
  ("sign in again"), not as the client's error. (#115)
- **"Sign in again" when a data source needs it.** When a server acting as
  the user answers that the identity provider wants the user at its sign-in
  page (`DATA_SOURCE_SIGN_IN_INTERACTION_REQUIRED` from OrionBelt Semantic
  Layer or Analytics, or the provider's `interaction_required` /
  `consent_required`), the chat stops the answer instead of letting the model
  retry, cancels any other tool still running, and offers a link. It ends
  the sign-in and signs the user in again through the provider's page
  (`prompt=login`, or `prompt=consent`), with Entra ID's claims challenge
  when Analytics passed one on. The link works once, for ten minutes, and
  only in the browser that showed it. The same answer from a server with its
  own credential (a BI token) is left to the model: a new sign-in to the
  chat would not change it. (#116)

### Dependencies
- `pyjwt[crypto]` is now a direct dependency (it already came with Chainlit;
  the `crypto` extra checks RS256/ES256 signatures). No new packages ship.
  (#113)
- `pydantic-ai` 2.71.0 and `pydantic-settings` 2.16.3. (#111)

### Internal
- Dev and CI tooling: `ruff` 0.17.6, `types-pyyaml` 6.0.12.20261113 and
  `astral-sh/setup-uv` 10.4.0. (#110, #111, #112)

## [1.7.1] - 2026-11-16

### Security
- **The Docker image no longer ships dependencies with known
  denial-of-service advisories.** `dnspython` 2.9.2 fixes excessive memory
  and CPU use (GHSA-vvf4-9x63-8xvv, high), and `opentelemetry-api` 1.45.2
  fixes quadratic-time `traceparent` parsing (GHSA-mf5v-w3w3-f6cg, medium).
  The 1.7.0 image locked 2.9.0 and 1.45.1, so it stays affected until it is
  replaced; a PyPI install that resolves its dependencies afresh picks up
  the fixed versions either way. (#105)

### Dependencies
- `pydantic-ai` 2.68.0 and `genai-prices` 0.2.3. (#106)

### Internal
- **Release notes come from `CHANGELOG.md`.** The release workflow publishes
  the tagged version's section here instead of GitHub's generated list of
  pull requests, which buried the features among the dependency bumps. A
  version bump without a section fails CI, so a tag cannot go out without
  its notes. (#104)
- Dev tooling: `pytest-asyncio` 1.5.0, `ruff` 0.17.5, `types-pyyaml`
  6.0.12.20261111. (#106, #107)

## [1.7.0] - 2026-11-12

### Upgrading from 1.6
- **MCP servers' instructions now reach the model.** The instructions a
  server sends when it connects were dropped before; they now go out with
  every request, each under its server's name and capped at 16,000
  characters. To keep a server's out, give its entry `instructions: false`
  in `mcp_servers.yaml`; for a built-in OrionBelt server, add an entry
  under its name. Without skills configured, nothing else changes: the
  greeting and the composer look as they did. (#102)

### Added
- **Agent Skills: `SKILL.md` folders the assistant loads when a task calls
  for one.** A skill is a folder holding a `SKILL.md` — `name` and
  `description` frontmatter, then markdown instructions — in the Agent
  Skills format, so skills written for other agents work here too. Folders
  in `./skills` and `~/.orionbelt-chat/skills` are picked up, or wherever
  the new `SKILLS_DIR` setting points; in Docker, mount one at
  `/app/runtime/skills`. Each request carries only the names and
  descriptions: the model loads a skill's instructions with `load_skill`,
  and a file they refer to with `read_skill_file`, only when the task needs
  it, and a loaded skill is never trimmed from the history. Nothing in a
  skill is executed, and reads stay inside its folder. A `SKILL.md` that
  cannot be used is named in the greeting with the reason. (#102)
- **Skills published by MCP servers are offered too.** A connected server
  serving `skill://<name>/SKILL.md` resources, as FastMCP's
  `SkillsDirectoryProvider` does, has its skills read over the same
  connection, so OrionBelt Analytics' `analytical-workflow`,
  `chart-examples`, `fan-trap-prevention` and `sql-best-practices` now
  reach the model. A local skill of the same name takes precedence, and
  `skills: false` on a server's entry leaves its skills out. (#102)
- **A Skills button under the message box switches skills on and off.** It
  opens a floating checklist of every skill, with its description and where
  it comes from, plus All and None. A change applies to the running chat
  at once, history kept, and is remembered in the browser, so each user of
  a shared deployment keeps their own. A loaded skill shows as a
  "Skill: name" step, and the answer it shaped ends with a "Skills used"
  line. (#102)
- **MCP elicitation: servers can ask you for input during a tool call.**
  Form mode renders the server's schema as an in-chat form with Submit,
  Decline and Cancel. URL mode shows the full link with its domain
  highlighted, warns about look-alike or unencrypted hosts, and opens it
  only when you click. Both protocol 2025-11-25 (`elicitation/create`) and
  2026-07-28 (`InputRequiredResult`) are handled. New settings:
  `MCP_ALLOW_ELICITATION` (default `true`) and
  `MCP_ELICITATION_TIMEOUT_SECONDS` (default `120`). (#80)

### Dependencies
- `pydantic-ai` 2.66.0, `mcp` 1.30.0, `fastmcp-slim` 3.4.10, `openai`
  3.35.1, `anthropic` 1.15.0, `pydantic-settings` 2.16.2, `python-dotenv`
  1.2.4, and security updates to `aiohttp` 3.14.4, `multidict` 6.9.1 and
  `urllib3` 2.8.0. (#71, #75, #79, #82, #83, #85, #86, #87, #88, #89, #93,
  #95, #99)

### Internal
- `main` merges through a merge queue, and CI runs the required checks on
  `merge_group` events. (#77)
- The third-party notice is built by the notice generator shared with the
  other OrionBelt repos. It names the licence BUSL-1.1, no longer calls
  MPL-2.0 permissive, and acknowledges `bidict` on the same footing as
  `certifi`, and the release check resolves it on Python 3.11, as CI does.
  (#67, #68, #69, #73)
- Dependabot groups security updates into one PR and no longer proposes
  Python minor or major bumps for the image. (#66, #94)
- `RELEASING.md` corrections. (#65, #72)
- Dev and CI tooling: `pytest-asyncio` 1.4.1.post1, `types-pyyaml`
  6.0.12.20261103, `astral-sh/setup-uv` 10.3.3, `docker/login-action`
  4.8.0, `docker/setup-qemu-action` 4.3.0, and other Actions updates. (#70,
  #74, #76, #81, #84, #90, #96, #97, #98, #100, #101)

[Unreleased]: https://github.com/ralforion/orionbelt-chat/compare/v1.11.0...HEAD
[1.11.0]: https://github.com/ralforion/orionbelt-chat/releases/tag/v1.11.0
[1.10.0]: https://github.com/ralforion/orionbelt-chat/releases/tag/v1.10.0
[1.9.0]: https://github.com/ralforion/orionbelt-chat/releases/tag/v1.9.0
[1.8.0]: https://github.com/ralforion/orionbelt-chat/releases/tag/v1.8.0
[1.7.1]: https://github.com/ralforion/orionbelt-chat/releases/tag/v1.7.1
[1.7.0]: https://github.com/ralforion/orionbelt-chat/releases/tag/v1.7.0
