# EU AI Act — transparency posture

How OrionBelt Chat meets the Article 50 transparency obligations of Regulation
(EU) 2024/1689, and why the technical choices are what they are. Article 50
applies from **2 August 2026**.

This document records engineering reasoning, not legal advice.

## Who is responsible

The Act's free-and-open-source exemption (Art. 2(12)) does **not** cover
systems falling under Article 50 — transparency obligations survive the
exemption by explicit carve-out. OrionBelt Chat is in any case distributed
under BUSL-1.1, which is source-available rather than free and open source, so
the exemption never applied. Art. 3(3) makes a provider a provider "whether
for payment or free of charge", so free distribution is not a shield either.

Anyone who clones this repository and runs it is a **deployer**, with their own
obligations. Under Art. 25 they additionally become a **provider** if they put
their own name or trademark on it, substantially modify it, or change its
intended purpose. Responsibility multiplies down the chain; it does not
transfer away from the upstream provider.

The practical consequence for this codebase: marking ships **on by default** so
downstream deployers inherit compliance rather than having to add it.

## Art. 50(1) — disclosure of AI interaction

A natural person interacting with an AI system must be informed of that fact at
the time of the first interaction. Disclosed in three places:

| Where | Source |
| --- | --- |
| UI chrome — "OrionBelt Chat – AI Assistant" | `orionbelt_chat/chainlit_config.toml`, `orionbelt_chat/public/header.js` |
| Welcome screen notice | `orionbelt_chat/chainlit.md` |
| First message of every session | `AI_DISCLOSURE` in `orionbelt_chat/app.py` |

The first-interaction message is sent *before* any agent work, so it reaches
the user even when the agent or its MCP servers fail to start.

Pinned by `tests/test_ai_disclosure.py`.

## Art. 50(2) — marking of generated output

Output must be marked in a machine-readable format and detectable as
artificially generated, using solutions that are effective, interoperable,
robust and reliable **as far as technically feasible**, accounting for the
specificities and limitations of each content type.

All marking derives from one provenance record built per turn in
`orionbelt_chat/provenance.py`, so every channel states the same thing. The record carries
the IPTC `digitalSourceType` term `trainedAlgorithmicMedia` — the interoperable
vocabulary shared with C2PA — plus the producing application, version, model
and timestamp.

| Channel | Marking | Source |
| --- | --- | --- |
| TTL, SPARQL, YAML downloads | `#` comment header | `mark_text` |
| SQL downloads | `--` comment header | `mark_text` |
| XML, RDF downloads | XML comment, after the declaration | `_mark_xml` |
| JSON downloads | `_provenance` object | `_mark_json` |
| JSON-LD downloads | `http://www.w3.org/ns/prov#wasGeneratedBy` | `_mark_json` |
| CSV, TSV downloads | adjacent `.prov.json` sidecar | `_marked_files` |
| PNG images from tools | XMP packet in an `iTXt` chunk | `mark_png` |
| Plotly charts | figure `meta` block plus a visible caption | `mark_figure` |
| Dashboards | record in the element props and `data-ai-provenance`, plus a visible caption | `dashboard_props` |
| Rendered page | `<meta name="ai-generated">` and `data-ai-generated` on non-user steps | `orionbelt_chat/public/header.js` |

Pinned by `tests/test_ai_provenance.py`.

### Why these choices

**Marking never corrupts the payload.** Every helper is a no-op when it cannot
mark safely: unknown extensions pass through, unparseable JSON passes through,
a top-level JSON array is not wrapped (that would change how consumers parse
it), and non-PNG bytes are returned untouched. An XML comment is placed after
the declaration because a declaration is only well-formed as the very first
construct in a document.

**CSV and TSV get a sidecar, not a header.** A leading `#` line breaks strict
CSV parsers. Marking a data file by making it unreadable is not "effective".

**JSON-LD is marked with an absolute IRI, not a compact `prov:` term.** A
compact term only expands correctly when `@context` is a mapping, and a
JSON-LD context may equally be a remote URL string, a list, absent entirely, or
already bind `prov` to a different namespace — in which case a compact term
expands to the wrong IRI, silently. The absolute IRI expands identically under
all of them and requires no edit to a context this app did not author.
Confirmed by expanding each context form with a JSON-LD processor.

**Charts are marked twice.** The `meta` block rides along in the figure JSON
the frontend receives, but Plotly's modebar PNG export is entirely client-side
and drops it. The visible caption is the only marking that survives that
export path.

**PNG XMP is written by hand.** An `iTXt` chunk with the `XML:com.adobe.xmp`
keyword is a short amount of `struct` and `zlib`, so image marking adds no
runtime dependency.

Idempotence keys off the AI marker (`trainedAlgorithmicMedia`), **not** off the
presence of XMP: a tool may emit a chart PNG that already carries unrelated
metadata, and treating any XMP as "already marked" would leave such images
unmarked. When an unrelated packet is present the marking is merged into it,
because PNG permits only one XMP packet and a second chunk would be ignored by
readers. If the existing packet cannot be parsed, ours is written first —
readers take the first packet they find, so marking never depends on metadata
we did not write being well-formed.

**DOM markers are a supplement, not the primary mechanism.** They make the
rendered page machine-inspectable, but they do not survive copy-paste. Content
that actually leaves the app is marked in-band.

### Why text watermarking is not attempted

Statistical watermarking of the chat prose itself (SynthID-Text and
equivalents) is **not technically feasible here**, and the Article 50(2)
feasibility qualifier is the basis for not attempting it:

- It requires logit-level access at generation time. This app is a client over
  OpenRouter, MLX, Ollama, Anthropic and OpenAI; it never sees logits, and no
  marking it applied would be consistent across providers.
- The zero-width-character alternative would silently corrupt the SQL, Turtle
  and CSV that users copy out of the chat — content whose correctness is the
  product.

The in-band marking above covers the payloads that leave the app, which is
where detection actually matters.

### C2PA Content Credentials — for deployers

C2PA signing is deliberately **not** enabled by default, and no signing key
ships in this repository. A private key in a public repository is worse than no
signing at all: every deployment would share one identity that anyone could
forge manifests against.

The XMP marking above is unsigned and needs no PKI — Art. 50(2) requires
content to be machine-readable and detectable, not cryptographically attested.
Deployers who want signed Content Credentials on chart images should supply
their own certificate and sign `mark_png` output before display. A self-signed
certificate produces a structurally valid manifest, but validators check the
signer against the C2PA trust list and will report it as an unknown source, so
it is suitable for verifying a pipeline, not for production provenance.

## Scope note

Much of what this app surfaces is query results and charts derived from the
deployer's own data via MCP tools, rather than synthetic media — arguably close
to the Art. 50(2) exemption for systems performing an assistive function that
does not substantially alter input data. The model-authored prose and the
generated SQL and Turtle clearly are generated content.

Marking is cheap enough that the code does not attempt to draw that line: every
channel is marked. The distinction is recorded here rather than encoded as
behaviour.
