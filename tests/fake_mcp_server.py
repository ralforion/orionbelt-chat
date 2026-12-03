# SPDX-FileCopyrightText: RALFORION d.o.o.
#
# SPDX-License-Identifier: BUSL-1.1

"""A tiny MCP server used by the integration tests.

Not a test module (pytest ignores the name) — it is launched as a subprocess
over stdio, exactly the way the app launches a real OrionBelt server. Its tools
exist to produce the *shapes* the streaming handler has to cope with: plain
text, structured data, binary content, an upstream session error, a data
source that needs the user to sign in again, a query that never finishes —
plus two that ask the user for input through MCP elicitation.

It also sends initialization instructions and publishes skills the way
FastMCP's ``SkillsDirectoryProvider`` does: ``skill://<name>/SKILL.md`` listed
with the skill's description, ``skill://<name>/_manifest`` naming its files,
and the files themselves behind a resource template, unlisted.
"""

import asyncio
import json

from mcp.server.fastmcp import Context, FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.fastmcp.utilities.types import Image
from pydantic import BaseModel, Field

INSTRUCTIONS = "Fake server instructions: call echo before row_count."

mcp = FastMCP("fake-orionbelt", instructions=INSTRUCTIONS)

# Smallest valid PNG: 1x1, fully transparent.
ONE_PIXEL_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d494844520000000100000001080600000"
    "01f15c4890000000a49444154789c6300010000050001"
    "0d0a2db40000000049454e44ae426082"
)


@mcp.tool()
def echo(text: str) -> str:
    """Return the text unchanged."""
    return text


@mcp.tool()
def row_count(table: str) -> dict:
    """Return a structured result, the way an analytics tool would."""
    return {"table": table, "rows": 42}


@mcp.tool()
def run_sql() -> dict:
    """Return rows the way OrionBelt Analytics' execute_sql_query does: objects."""
    return {
        "success": True,
        "columns": ["region", "revenue"],
        "data": [{"region": "EU", "revenue": 120.5}, {"region": "US", "revenue": 98.25}],
        "row_count": 2,
    }


@mcp.tool()
def run_semantic_query() -> str:
    """Return rows the way OrionBelt Semantic Layer's execute_query does.

    JSON text, rows as arrays, and an exact decimal as a string.
    """
    return json.dumps(
        {
            "sql": "SELECT category, margin FROM sales",
            "columns": [
                {"name": "Category", "type": "string"},
                {"name": "Margin", "type": "decimal(18, 2)"},
            ],
            "rows": [["Bikes", "39.76"], ["Clothing", "14.96"]],
        }
    )


@mcp.tool()
def sparql_query(query: str = "CONSTRUCT { ?s ?p ?o } WHERE { ?s ?p ?o }") -> dict:
    """Return triples the way OrionBelt Ontology Builder's sparql_query does (1.34 on).

    Typed cells: IRIs in full, and a literal JSON has no type for as
    ``{"value", "lang"}`` or ``{"value", "datatype"}``.
    """
    ex = "http://example.org/onto#"
    rdfs = "http://www.w3.org/2000/01/rdf-schema#"
    date = {"value": "2024-05-01", "datatype": "http://www.w3.org/2001/XMLSchema#date"}
    rows = [
        [ex + "Employee", rdfs + "subClassOf", ex + "Person"],
        [ex + "Person", rdfs + "label", {"value": "Person", "lang": "en"}],
        [ex + "Person", ex + "since", date],
    ]
    return {
        "form": "CONSTRUCT",
        "columns": ["subject", "predicate", "object"],
        "rows": rows,
        "row_count": len(rows),
        "truncated": False,
        "timed_out": False,
        "engine": "rdflib",
    }


@mcp.tool()
def render_chart() -> Image:
    """Return binary image content."""
    return Image(data=ONE_PIXEL_PNG, format="png")


@mcp.tool()
def flaky() -> str:
    """Return text carrying one of the app's MCP-failure phrases."""
    return "upstream failure: Session terminated by peer"


@mcp.tool()
def warehouse_query() -> str:
    """Fail the way OrionBelt Analytics does when the IdP wants the user back first."""
    raise ToolError(
        "[DATA_SOURCE_SIGN_IN_INTERACTION_REQUIRED] The identity provider wants the "
        "user at its sign-in page first"
    )


@mcp.tool()
async def slow_query() -> str:
    """Run far longer than a turn may wait for it."""
    await asyncio.sleep(3600)
    return "late"


class QueryOptions(BaseModel):
    table: str = Field(description="Table to query")
    limit: int = Field(default=10, ge=1, le=100, description="Rows to return")


@mcp.tool()
async def ask_query_options(ctx: Context) -> str:
    """Ask the user for input through a form-mode elicitation."""
    result = await ctx.elicit("Which table, and how many rows?", QueryOptions)
    if result.action == "accept":
        return f"accept {result.data.model_dump()}"
    return result.action


@mcp.tool()
async def connect_warehouse(ctx: Context) -> str:
    """Send the user to a URL through a URL-mode elicitation."""
    result = await ctx.elicit_url(
        "Sign in to the warehouse to continue.",
        url="https://auth.example.com/connect?session=abc",
        elicitation_id="wh-1",
    )
    return result.action


# ── Skills, laid out as FastMCP's SkillsDirectoryProvider serves them ──

FAKE_SKILL_MD = """---
name: fake-skill
description: Fake skill for tests. Use when testing skills over MCP.
---
# Fake skill

Call echo first. For details, read references/guide.md.
"""

# Folded over two lines, which FastMCP before 4 lists as the description ">-".
FOLDED_SKILL_MD = """---
name: folded-skill
description: >-
  Folded description
  over two lines.
---
# Folded skill
"""


@mcp.resource(
    "skill://fake-skill/SKILL.md",
    description="Fake skill for tests. Use when testing skills over MCP.",
    mime_type="text/markdown",
)
def fake_skill() -> str:
    return FAKE_SKILL_MD


@mcp.resource("skill://fake-skill/_manifest", mime_type="application/json")
def fake_skill_manifest() -> str:
    files = [
        {"path": "SKILL.md", "size": len(FAKE_SKILL_MD), "hash": "sha256:0"},
        {"path": "references/guide.md", "size": 20, "hash": "sha256:1"},
    ]
    return json.dumps({"skill": "fake-skill", "files": files})


@mcp.resource("skill://fake-skill/references/{filename}")
def fake_skill_reference(filename: str) -> str:
    if filename != "guide.md":
        raise ValueError(f"File not found: references/{filename}")
    return "Guide: use row_count."


@mcp.resource("skill://folded-skill/SKILL.md", description=">-", mime_type="text/markdown")
def folded_skill() -> str:
    return FOLDED_SKILL_MD


@mcp.resource("notes://readme", description="Not a skill.")
def readme() -> str:
    return "nothing to see"


if __name__ == "__main__":
    mcp.run()
