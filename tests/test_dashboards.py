# SPDX-FileCopyrightText: RALFORION d.o.o.
#
# SPDX-License-Identifier: BUSL-1.1

"""Dashboards: query results kept by the chat, laid out by the model, drawn by Perspective.

The end-to-end path — a real MCP server's result kept by the real hook, the
model naming it in `show_dashboard` — is in `test_mcp_integration.py`.
"""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import chainlit.element
import pytest
from pydantic_ai import ModelRetry, RunContext
from pydantic_ai.messages import ModelRequest, ToolReturnPart, UserPromptPart
from pydantic_ai.models.test import TestModel
from pydantic_ai.usage import RunUsage

from orionbelt_chat import app, dashboards
from orionbelt_chat.dashboards import (
    DASHBOARD_CARD,
    DASHBOARD_ELEMENT,
    DASHBOARD_SPEC,
    PANE_TITLE_PREFIX,
    RESULT_ID_KEY,
    DashboardView,
    ResultStore,
    card_props,
    dashboard_props,
    dashboard_toolset,
    keep_table,
    read_table,
)
from orionbelt_chat.provenance import provenance_record

PACKAGE = Path(dashboards.__file__).parent

OBA_RESULT = {
    "success": True,
    "columns": ["region", "order_month", "revenue", "orders"],
    "data": [
        {"region": "EU", "order_month": "2024-01-01", "revenue": 120.5, "orders": 3},
        {"region": "US", "order_month": "2024-02-01", "revenue": 98, "orders": 5},
    ],
    "row_count": 2,
}

OBSL_RESULT = json.dumps(
    {
        "sql": "SELECT ...",
        "columns": [
            {"name": "Category", "type": "string"},
            {"name": "Margin", "type": "decimal(18, 2)"},
            {"name": "Units", "type": "number"},
            {"name": "Shipped", "type": "datetime"},
        ],
        "rows": [
            ["Bikes", "39.76", 3750, "2024-01-31T10:00:00+01:00"],
            ["Clothing", "14.96", 3260, None],
        ],
    }
)


XSD = "http://www.w3.org/2001/XMLSchema#"
RDFS = "http://www.w3.org/2000/01/rdf-schema#"
EX = "http://example.org/onto#"

# OrionBelt Ontology Builder's sparql_query, from 1.34: typed cells, IRIs in
# full, and literals JSON has no type for as {value, lang} or {value, datatype}.
SPARQL_SELECT = {
    "form": "SELECT",
    "columns": ["class", "label", "members", "share", "since", "updated", "abstract"],
    "rows": [
        [
            EX + "Person",
            {"value": "Person", "lang": "en"},
            42,
            {"value": "0.1234567890123456789012345678", "datatype": XSD + "decimal"},
            {"value": "2024-05-01", "datatype": XSD + "date"},
            {"value": "2024-05-01T10:00:00Z", "datatype": XSD + "dateTime"},
            False,
        ],
        [EX + "Org", {"value": "Organisation", "lang": "en"}, 7, 0.5, None, None, True],
    ],
    "row_count": 2,
    "truncated": False,
}

SPARQL_CONSTRUCT = {
    "form": "CONSTRUCT",
    "columns": ["subject", "predicate", "object"],
    "rows": [
        [EX + "Employee", RDFS + "subClassOf", EX + "Person"],
        [EX + "Person", RDFS + "label", {"value": "Person", "lang": "en"}],
        [EX + "Person", EX + "headcount", 3],
        [EX + "Person", EX + "abstract", True],
    ],
    "row_count": 4,
    "truncated": False,
}


def show_dashboard(store: ResultStore, **kwargs):
    tool = dashboard_toolset(lambda: store).tools["show_dashboard"].function
    views = [DashboardView.model_validate(v) for v in kwargs.pop("views")]
    return asyncio.run(tool(views=views, **kwargs))


class TestReadTable:
    def test_rows_as_objects(self):
        table = read_table(OBA_RESULT)
        assert table.schema == {
            "region": "string",
            "order_month": "date",
            "revenue": "float",
            "orders": "integer",
        }
        assert table.data["revenue"] == [120.5, 98.0]
        assert table.data["region"] == ["EU", "US"]
        assert (table.row_count, table.truncated) == (2, False)

    def test_rows_as_arrays_with_declared_types(self):
        table = read_table(OBSL_RESULT)
        assert table.schema == {
            "Category": "string",
            "Margin": "float",
            "Units": "integer",
            "Shipped": "datetime",
        }
        # Exact decimals arrive as text; a chart needs them as numbers.
        assert table.data["Margin"] == [39.76, 14.96]
        assert table.data["Shipped"] == ["2024-01-31T10:00:00+01:00", None]

    @pytest.mark.parametrize(
        "value",
        [
            {"table": "orders", "rows": 42},
            "plain text",
            "{not json",
            {"columns": ["a"], "data": []},
            {"columns": ["a", "a"], "rows": [[1, 2]]},
            {"columns": ["a", "b"], "rows": [[1]]},
            {"columns": [{"type": "string"}], "rows": [["x"]]},
            ["a", "b"],
            None,
        ],
    )
    def test_anything_else_holds_no_table(self, value):
        assert read_table(value) is None

    def test_integers_past_32_bits_widen(self):
        # Perspective's `integer` wraps silently past 32 bits.
        table = read_table({"columns": ["n"], "data": [{"n": 1}, {"n": 2**31 + 5}]})
        assert table.schema["n"] == "float"
        assert table.data["n"] == [1.0, float(2**31 + 5)]

    def test_integers_past_float_precision_stay_exact_as_text(self):
        table = read_table({"columns": ["id"], "data": [{"id": 2**60 + 1}]})
        assert table.schema["id"] == "string"
        assert table.data["id"] == [str(2**60 + 1)]

    def test_non_finite_numbers_become_empty(self):
        table = read_table({"columns": ["x"], "data": [{"x": float("nan")}, {"x": 1.5}]})
        assert table.data["x"] == [None, 1.5]

    def test_mixed_cells_are_text(self):
        table = read_table({"columns": ["x"], "data": [{"x": 1}, {"x": "a"}, {"x": {"k": 1}}]})
        assert table.schema["x"] == "string"
        assert table.data["x"] == ["1", "a", '{"k": 1}']

    def test_rows_past_the_limit_are_left_out_and_said_so(self, monkeypatch):
        monkeypatch.setattr(dashboards, "MAX_ROWS", 1)
        table = read_table(OBA_RESULT)
        assert (table.row_count, table.truncated) == (1, True)
        assert table.data["region"] == ["EU"]

    def test_sparql_literals_are_read_as_their_values(self):
        table = read_table(SPARQL_SELECT)
        assert table.schema == {
            "class": "string",
            "label": "string",
            "members": "integer",
            "share": "float",
            "since": "date",
            "updated": "datetime",
            "abstract": "boolean",
        }
        # The text alone, as SPARQL's CSV results have it.
        assert table.data["label"] == ["Person", "Organisation"]
        assert table.data["share"] == [0.1234567890123456789012345678, 0.5]
        assert table.data["since"] == ["2024-05-01", None]
        assert table.data["class"] == [EX + "Person", EX + "Org"]

    @pytest.mark.parametrize(
        "cells, data",
        [
            # A datatype Perspective has no type for.
            ([{"value": "2024", "datatype": XSD + "gYear"}], ["2024"]),
            # Not valid for its datatype, beside a number.
            ([{"value": "many", "datatype": XSD + "integer"}, 5], ["many", "5"]),
            # A number beside text.
            ([{"value": "1.5", "datatype": XSD + "decimal"}, "a"], ["1.5", "a"]),
            # A date beside text.
            ([{"value": "2024-05-01", "datatype": XSD + "date"}, "soon"], ["2024-05-01", "soon"]),
        ],
    )
    def test_literals_their_column_does_not_fit_are_text(self, cells, data):
        table = read_table({"columns": ["x"], "rows": [[cell] for cell in cells]})
        assert (table.schema["x"], table.data["x"]) == ("string", data)

    def test_other_objects_are_not_literals(self):
        cell = {"value": "x", "lang": "en", "note": 1}
        table = read_table({"columns": ["x"], "rows": [[cell]]})
        assert table.data["x"] == [json.dumps(cell)]

    def test_triples_mix_things_and_literals_as_text(self):
        table = read_table(SPARQL_CONSTRUCT)
        assert table.schema == {"subject": "string", "predicate": "string", "object": "string"}
        # A boolean as SPARQL writes it, not as Python does.
        assert table.data["object"] == [EX + "Person", "Person", "3", "true"]


class TestStore:
    def test_ids_count_up_and_the_oldest_goes(self):
        store = ResultStore(limit=2)
        table = read_table(OBA_RESULT)
        assert [store.add(table) for _ in range(3)] == ["r1", "r2", "r3"]
        assert store.ids() == ["r2", "r3"]
        assert store.get("r1") is None

    def test_dashboards_are_kept_to_their_own_limit(self):
        store = ResultStore(dashboards=1)
        first, second = store.new_dashboard_id(), store.new_dashboard_id()
        store.keep_dashboard(first, {"title": "a"})
        store.keep_dashboard(second, {"title": "b"})
        assert (first, second) == ("d1", "d2")
        assert store.dashboard(first) is None
        assert store.dashboard(second) == {"title": "b"}

    def test_a_redrawing_replaces_and_counts_as_the_latest_use(self):
        store = ResultStore(dashboards=2)
        store.keep_dashboard("d1", {"title": "a"})
        store.keep_dashboard("d2", {"title": "b"})
        assert store.keep_dashboard("d1", {"title": "a2"}) == 2
        store.keep_dashboard("d3", {"title": "c"})
        # d2 was the least recently drawn.
        assert store.dashboard_ids() == ["d1", "d3"]
        assert (store.dashboard("d1"), store.revision("d1")) == ({"title": "a2"}, 2)
        assert store.revision("d2") == 0

    def test_the_query_is_kept_from_the_result_or_the_call(self):
        store = ResultStore()
        keep_table("execute_sql_query", OBA_RESULT, store, args={"sql_query": "SELECT 1"})
        keep_table("execute_query", OBSL_RESULT, store, args={"query_json": "{}"})
        # OBSL reports the SQL it compiled, which says more than its query object.
        assert [store.get(i).query for i in ("r1", "r2")] == ["SELECT 1", "SELECT ..."]

    def test_a_table_is_kept_and_its_id_goes_to_the_model_first(self):
        store = ResultStore()
        value = keep_table("execute_sql_query", OBA_RESULT, store)
        assert next(iter(value)) == RESULT_ID_KEY
        assert value == {RESULT_ID_KEY: "r1", **OBA_RESULT}
        assert store.get("r1").source == "execute_sql_query"

    def test_json_text_stays_text_as_the_server_wrote_it(self):
        text = json.dumps(json.loads(OBSL_RESULT), indent=2)
        value = keep_table("execute_query", "\n" + text, ResultStore())
        assert isinstance(value, str)
        assert value.startswith('\n{"chat_result_id": "r1", ')
        assert value.endswith(text[1:])
        assert json.loads(value) == {RESULT_ID_KEY: "r1", **json.loads(OBSL_RESULT)}

    def test_a_text_result_is_still_trimmed_once_old(self):
        # Made a dict, a result went out whole with every later request:
        # history trimming shortens text only.
        rows = [[f"product {i}", f"{i}.50", i, None] for i in range(20_000)]
        big = json.dumps({**json.loads(OBSL_RESULT), "rows": rows})
        kept = keep_table("execute_query", big, ResultStore())
        messages = [
            ModelRequest(
                parts=[ToolReturnPart(tool_name="execute_query", content=kept, tool_call_id="1")]
            ),
            *(
                ModelRequest(parts=[UserPromptPart(content=f"turn {i}")])
                for i in range(app.HISTORY_KEEP_RECENT)
            ),
        ]
        (trimmed,) = app._trim_history(messages)[0].parts
        assert isinstance(trimmed.content, str)
        assert len(trimmed.content) < 1_000
        assert trimmed.content.startswith('{"chat_result_id": "r1"')

    def test_other_results_pass_unchanged(self):
        store = ResultStore()
        assert keep_table("describe_model", "some text", store) == "some text"
        assert store.ids() == []

    def test_outside_a_session_nothing_is_kept(self):
        assert keep_table("execute_sql_query", OBA_RESULT) is OBA_RESULT


class TestShowDashboard:
    VIEW = {
        "result_id": "r1",
        "plugin": "Y Bar",
        "group_by": ["region"],
        "columns": ["revenue"],
        "aggregates": {"revenue": "avg", "orders": {"name": "weighted mean", "by": "revenue"}},
        "filter": [{"column": "orders", "op": ">=", "value": 2}],
        "sort": [{"column": "revenue", "order": "desc"}],
    }

    @pytest.fixture
    def store(self):
        store = ResultStore()
        keep_table("execute_sql_query", OBA_RESULT, store)
        return store

    def test_the_layout_travels_as_metadata(self, store):
        result = show_dashboard(store, title="Revenue", views=[self.VIEW])
        spec = result.metadata[DASHBOARD_SPEC]
        assert spec["title"] == "Revenue"
        assert spec["views"] == [
            {
                "result_id": "r1",
                "config": {
                    "plugin": "Y Bar",
                    "group_by": ["region"],
                    "columns": ["revenue"],
                    "aggregates": {"revenue": "avg", "orders": ["weighted mean", ["revenue"]]},
                    "filter": [["orders", ">=", 2]],
                    "sort": [["revenue", "desc"]],
                },
            }
        ]
        assert "r1 as Y Bar" in result.return_value

    def test_an_unknown_result_names_the_kept_ones(self, store):
        with pytest.raises(ModelRetry, match=r"'r9'.*kept: r1"):
            show_dashboard(store, title="x", views=[{**self.VIEW, "result_id": "r9"}])

    @pytest.mark.parametrize(
        "change",
        [
            {"group_by": ["country"]},
            {"columns": ["revenue", "profit"]},
            {"aggregates": {"price": "sum"}},
            {"aggregates": {"revenue": {"name": "max by", "by": "date"}}},
            {"filter": [{"column": "year", "op": "==", "value": 1}]},
            {"sort": [{"column": "year"}]},
        ],
    )
    def test_an_unknown_column_names_the_real_ones(self, store, change):
        with pytest.raises(ModelRetry, match=r"region \(string\), order_month \(date\)"):
            show_dashboard(store, title="x", views=[{**self.VIEW, **change}])

    def test_no_session_is_an_error_result_not_a_crash(self):
        tool = dashboard_toolset(lambda: None).tools["show_dashboard"].function
        result = asyncio.run(tool(title="x", views=[DashboardView(result_id="r1")]))
        assert result.return_value.startswith("Error:")

    def test_the_schema_holds_no_tuples(self):
        # A tuple is a `prefixItems` schema, which some providers reject, and
        # tool definitions go out with every request.
        ctx = RunContext(deps=None, model=TestModel(), usage=RunUsage())
        tools = asyncio.run(dashboard_toolset(lambda: None).get_tools(ctx))
        schema = json.dumps(tools["show_dashboard"].tool_def.parameters_json_schema)
        assert "prefixItems" not in schema


class TestGraph:
    @pytest.fixture
    def store(self):
        store = ResultStore()
        keep_table("sparql_query", SPARQL_CONSTRUCT, store)  # r1
        keep_table("sparql_query", SPARQL_SELECT, store)  # r2
        return store

    @staticmethod
    def config(result):
        return result.metadata[DASHBOARD_SPEC]["views"][0]["config"]

    def test_a_construct_result_draws_its_triples_by_default(self, store):
        result = show_dashboard(store, title="T", views=[{"result_id": "r1", "plugin": "Graph"}])
        assert self.config(result) == {
            "plugin": "Graph",
            "columns": ["subject", "object", "predicate"],
        }
        assert "r1 as Graph" in result.return_value

    def test_any_two_columns_draw_links_filtered_and_sorted(self, store):
        view = {
            "result_id": "r2",
            "plugin": "Graph",
            "columns": ["class", "label"],
            "filter": [{"column": "members", "op": ">", "value": 10}],
            "sort": [{"column": "class"}],
        }
        assert self.config(show_dashboard(store, title="T", views=[view])) == {
            "plugin": "Graph",
            "columns": ["class", "label"],
            "filter": [["members", ">", 10]],
            "sort": [["class", "asc"]],
        }

    @pytest.mark.parametrize(
        "change",
        [
            {"result_id": "r2"},  # no columns, and no triples to fall back on
            {"columns": ["subject"]},
            {"result_id": "r2", "columns": ["class", "label", "members", "share"]},
            {"columns": ["subject", "subject"]},
            {"columns": ["subject", None]},
        ],
    )
    def test_it_needs_two_or_three_different_columns(self, store, change):
        view = {"result_id": "r1", "plugin": "Graph", **change}
        with pytest.raises(ModelRetry, match=r"needs columns \[source, target\]"):
            show_dashboard(store, title="T", views=[view])

    @pytest.mark.parametrize(
        "change",
        [
            {"group_by": ["subject"]},
            {"split_by": ["predicate"]},
            {"aggregates": {"object": "count"}},
        ],
    )
    def test_it_takes_no_pivots(self, store, change):
        view = {"result_id": "r1", "plugin": "Graph", **change}
        with pytest.raises(ModelRetry, match="no group_by, split_by or aggregates"):
            show_dashboard(store, title="T", views=[view])

    def test_an_unknown_column_names_the_real_ones(self, store):
        view = {"result_id": "r1", "plugin": "Graph", "columns": ["subject", "parent"]}
        with pytest.raises(ModelRetry, match=r"no column 'parent'.*subject \(string\)"):
            show_dashboard(store, title="T", views=[view])

    def test_the_element_learns_where_vis_network_loads_from(self, store):
        result = show_dashboard(store, title="T", views=[{"result_id": "r1", "plugin": "Graph"}])
        spec = result.metadata[DASHBOARD_SPEC]
        props = dashboard_props(spec, store, provenance_record(), "https://cdn.example/npm/")
        assert props["network"] == {
            "cdn": "https://cdn.example/npm",
            "version": dashboards.VIS_NETWORK_VERSION,
        }


class TestRedrawInPlace:
    @pytest.fixture
    def store(self):
        store = ResultStore()
        keep_table("execute_sql_query", OBA_RESULT, store)
        return store

    def test_a_new_dashboard_gets_an_id_the_model_is_told(self, store):
        result = show_dashboard(store, title="T", views=[{"result_id": "r1"}])
        assert result.metadata[DASHBOARD_SPEC]["dashboard_id"] == "d1"
        assert result.return_value.startswith("Dashboard d1 'T' is shown to the user")

    def test_naming_a_kept_dashboard_redraws_it(self, store):
        store.keep_dashboard("d1", {"title": "T", "views": []})
        result = show_dashboard(store, title="T2", views=[{"result_id": "r1"}], dashboard_id="d1")
        assert result.metadata[DASHBOARD_SPEC]["dashboard_id"] == "d1"
        assert "d1 'T2' is redrawn in place" in result.return_value

    def test_naming_an_unknown_dashboard_names_the_kept_ones(self, store):
        store.keep_dashboard("d1", {"title": "T", "views": []})
        with pytest.raises(ModelRetry, match=r"'d4'.*kept: d1"):
            show_dashboard(store, title="T", views=[{"result_id": "r1"}], dashboard_id="d4")


class TestHandEdits:
    PROPS = {
        "title": "Sales",
        "views": [{"table": "r1", "config": {"plugin": "Y Bar", "group_by": ["region"]}}],
    }
    EDITED = {
        "plugin": "Y Area",
        "title": "Revenue",
        "group_by": ["order_month"],
        "split_by": ["region"],
        "columns": ["revenue", None],
        "aggregates": {"revenue": "avg", "orders": ["weighted mean", ["revenue"]]},
        "filter": [["region", "in", ["EU", "US"]]],
        "sort": [["revenue", "desc"]],
        "expressions": {"margin": '"revenue" * 0.2'},
        "plugin_config": {},
    }

    @pytest.fixture
    def store(self):
        store = ResultStore()
        store.keep_dashboard("d1", json.loads(json.dumps(self.PROPS)))
        return store

    def test_only_the_layout_is_kept(self):
        saved = {**self.EDITED, "table": "x9Ab", "theme": "Pro Dark", "settings": True}
        assert dashboards.clean_view_config(saved) == self.EDITED

    @pytest.mark.parametrize("config", [None, [], {"group_by": ["a"]}, {"plugin": 3}])
    def test_anything_without_a_plugin_is_not_a_layout(self, config):
        assert dashboards.clean_view_config(config) is None

    def test_an_oversized_layout_is_refused(self, monkeypatch):
        monkeypatch.setattr(dashboards, "MAX_VIEW_CONFIG_BYTES", 20)
        assert dashboards.clean_view_config(self.EDITED) is None

    def test_the_model_reads_it_in_show_dashboard_terms(self):
        assert dashboards.view_args("r1", self.EDITED) == {
            "result_id": "r1",
            "plugin": "Y Area",
            "title": "Revenue",
            "group_by": ["order_month"],
            "split_by": ["region"],
            "columns": ["revenue", None],
            "aggregates": {"revenue": "avg", "orders": {"name": "weighted mean", "by": "revenue"}},
            "filter": [{"column": "region", "op": "in", "value": ["EU", "US"]}],
            "sort": [{"column": "revenue", "order": "desc"}],
        }

    def test_what_it_reads_is_a_valid_view(self):
        args = dashboards.view_args("r1", self.EDITED)
        assert DashboardView.model_validate(args).viewer_config()["aggregates"] == {
            "revenue": "avg",
            "orders": ["weighted mean", ["revenue"]],
        }

    def test_the_next_message_says_what_changed_once(self, store):
        assert store.save_view("d1", 1, 0, self.EDITED)
        prompt = dashboards.with_hand_edits("and now?", store)
        assert prompt.startswith("and now?\n\n## Dashboards the user changed")
        assert "- d1 'Sales'" in prompt
        assert '"plugin": "Y Area"' in prompt
        assert "computed columns margin" in prompt
        assert dashboards.with_hand_edits("again", store) == "again"

    def test_a_redrawing_supersedes_hand_edits(self, store):
        store.save_view("d1", 1, 0, self.EDITED)
        store.keep_dashboard("d1", json.loads(json.dumps(self.PROPS)))
        assert store.take_hand_edits() == []

    def test_nothing_changed_adds_nothing(self, store):
        assert dashboards.with_hand_edits("hi", store) == "hi"
        assert dashboards.with_hand_edits("hi", None) == "hi"


class TestElementProps:
    def test_each_result_goes_once_with_the_provenance(self):
        store = ResultStore()
        keep_table("execute_sql_query", OBA_RESULT, store)
        spec = {
            "title": "T",
            "views": [
                {"result_id": "r1", "config": {"plugin": "Y Bar"}},
                {"result_id": "r1", "config": {"plugin": "Datagrid"}},
            ],
        }
        record = provenance_record("test/model")
        props = dashboard_props(spec, store, record, "https://cdn.example/npm/")
        assert list(props["tables"]) == ["r1"]
        assert props["tables"]["r1"]["data"]["revenue"] == [120.5, 98.0]
        assert [v["table"] for v in props["views"]] == ["r1", "r1"]
        assert props["perspective"]["cdn"] == "https://cdn.example/npm"
        assert props["provenance"] == record
        assert props["caption"].startswith("AI-generated content · OrionBelt Chat")

    def test_none_when_no_result_is_kept_any_more(self):
        spec = {"title": "T", "views": [{"result_id": "r1", "config": {}}]}
        assert dashboard_props(spec, ResultStore(), provenance_record(), "https://x") is None

    def test_the_card_carries_no_rows(self):
        props = {
            "title": "",
            "views": [
                {"table": "r1", "config": {"plugin": "Y Bar", "title": "Revenue"}},
                {"table": "r2", "config": {"plugin": "Datagrid"}},
            ],
            "tables": {"r1": {"data": {"x": [1]}}},
        }
        card = card_props("d3", props)
        assert card == {
            "id": "d3",
            "title": "Dashboard",
            # As the views' titles read on the dashboard.
            "summary": "Revenue (r1) · Datagrid (r2)",
            "action": "open_dashboard",
        }

    def test_every_plugin_the_model_may_name_is_loaded(self):
        # A plugin the element does not import leaves the view blank.
        from typing import get_args

        element = (PACKAGE / "public" / "elements" / f"{DASHBOARD_ELEMENT}.jsx").read_text()
        own_package = {"Datagrid": "viewer-datagrid", "Summary": "viewer-summary"}
        for plugin in get_args(dashboards.Plugin):
            if plugin == dashboards.GRAPH_PLUGIN:
                # Drawn by vis-network instead.
                assert f'const GRAPH = "{plugin}";' in element
                assert "/vis-network@${version}/" in element
                continue
            package = own_package.get(plugin, "viewer-charts")
            assert f'pkg("{package}",' in element, f"{plugin} needs {package}"

    def test_the_elements_ship_with_the_package(self):
        elements = PACKAGE / "public" / "elements"
        assert (elements / f"{DASHBOARD_ELEMENT}.jsx").is_file()
        assert (elements / f"{DASHBOARD_CARD}.jsx").is_file()

    def test_header_js_lets_the_dashboard_pane_stay_open(self):
        # header.js closes every side pane a pill did not ask for, except one
        # whose title starts with this prefix.
        header_js = (PACKAGE / "public" / "header.js").read_text(encoding="utf-8")
        assert f'var DASHBOARD_PREFIX = "{PANE_TITLE_PREFIX}";' in header_js


class TestSidePane:
    """`_show_dashboard` and the card's action, with Chainlit's session faked."""

    @pytest.fixture
    def chat(self, monkeypatch):
        session: dict = {}
        sidebar = SimpleNamespace(set_title=AsyncMock(), set_elements=AsyncMock())
        removed: list = []
        toast = AsyncMock()

        async def remove(element):
            removed.append(element)

        monkeypatch.setattr(app.cl.CustomElement, "remove", remove)
        context = SimpleNamespace(
            session=SimpleNamespace(thread_id="t1"), emitter=SimpleNamespace(send_toast=toast)
        )
        with (
            patch.object(app.cl, "user_session") as user_session,
            patch.object(app.cl, "ElementSidebar", sidebar),
            patch.object(app.cl, "context", context),
            # An element takes its thread from Chainlit's own handle on the context.
            patch.object(chainlit.element, "context", context),
        ):
            user_session.get.side_effect = lambda k, d=None: session.get(k, d)
            user_session.set.side_effect = session.__setitem__
            yield SimpleNamespace(session=session, sidebar=sidebar, removed=removed, toast=toast)

    @staticmethod
    def result(title: str, store: ResultStore, **kwargs) -> app.ToolResult:
        returned = show_dashboard(store, title=title, views=[{"result_id": "r1"}], **kwargs)
        return app.ToolResult(
            call_id="c1",
            tool_name="show_dashboard",
            text=returned.return_value,
            binaries=[],
            content=returned.return_value,
            metadata=returned.metadata,
        )

    def test_a_dashboard_opens_beside_the_chat_and_leaves_a_card(self, chat):
        store = dashboards.session_results()
        keep_table("execute_sql_query", OBA_RESULT, store)
        card = asyncio.run(app._show_dashboard(self.result("Sales", store), provenance_record()))

        assert card.name == DASHBOARD_CARD
        assert card.props["id"] == "d1"
        chat.sidebar.set_title.assert_awaited_once_with(PANE_TITLE_PREFIX + "Sales")
        (elements,), kwargs = chat.sidebar.set_elements.await_args
        assert kwargs == {"key": "d1:1"}
        # Inline, not "side": Chainlit merges side elements with the tool lists.
        assert elements[0].name == DASHBOARD_ELEMENT
        assert elements[0].display == "inline"
        assert (elements[0].props["id"], elements[0].props["revision"]) == ("d1", 1)
        assert elements[0].props["save_action"] == "save_dashboard_view"
        assert elements[0].props["tables"]["r1"]["data"]["region"] == ["EU", "US"]

    def test_a_redrawing_replaces_the_pane_and_updates_the_card(self, chat, monkeypatch):
        store = dashboards.session_results()
        keep_table("execute_sql_query", OBA_RESULT, store)
        card = asyncio.run(app._show_dashboard(self.result("Sales", store), provenance_record()))
        card.for_id = "message-1"  # sent with the answer
        updated = AsyncMock()
        monkeypatch.setattr(app.cl.CustomElement, "update", updated)

        redrawn = self.result("Sales by region", store, dashboard_id="d1")
        assert asyncio.run(app._show_dashboard(redrawn, provenance_record())) is None

        assert chat.sidebar.set_elements.await_args.kwargs == {"key": "d1:2"}
        assert card.props["title"] == "Sales by region"
        assert json.loads(card.content) == card.props
        updated.assert_awaited_once()

    def test_a_card_not_yet_sent_goes_as_it_is_now(self, chat, monkeypatch):
        store = dashboards.session_results()
        keep_table("execute_sql_query", OBA_RESULT, store)
        card = asyncio.run(app._show_dashboard(self.result("Sales", store), provenance_record()))
        updated = AsyncMock()
        monkeypatch.setattr(app.cl.CustomElement, "update", updated)

        redrawn = self.result("Sales by region", store, dashboard_id="d1")
        asyncio.run(app._show_dashboard(redrawn, provenance_record()))
        assert card.props["title"] == "Sales by region"
        updated.assert_not_awaited()

    def test_a_hand_edit_is_saved_for_the_revision_on_screen(self, chat):
        store = dashboards.session_results()
        keep_table("execute_sql_query", OBA_RESULT, store)
        asyncio.run(app._show_dashboard(self.result("Sales", store), provenance_record()))
        layout = {"plugin": "Y Area", "group_by": ["region"], "theme": "Pro Dark"}

        def save(**payload):
            return asyncio.run(app.on_save_dashboard_view(SimpleNamespace(payload=payload)))

        assert save(id="d1", revision=1, view=0, config=layout) == {"saved": True}
        assert store.dashboard("d1")["views"][0]["config"] == {
            "plugin": "Y Area",
            "group_by": ["region"],
        }
        assert save(id="d1", revision=2, view=0, config=layout) == {"saved": False}
        assert save(id="d1", revision=1, view=5, config=layout) == {"saved": False}
        assert save(id="d1", revision="x", view=0, config=layout) == {"saved": False}
        assert save(id="d1", view=0, config=layout) == {"saved": False}

    def test_the_card_opens_it_again_in_place_of_the_last(self, chat):
        store = dashboards.session_results()
        keep_table("execute_sql_query", OBA_RESULT, store)
        asyncio.run(app._show_dashboard(self.result("Sales", store), provenance_record()))
        first = chat.sidebar.set_elements.await_args.args[0][0]

        opened = asyncio.run(app.on_open_dashboard(SimpleNamespace(payload={"id": "d1"})))
        assert opened == {"opened": True}
        assert chat.removed == [first]
        assert chat.sidebar.set_elements.await_args.kwargs == {"key": "d1:1"}

    def test_a_dashboard_no_longer_kept_says_so(self, chat):
        opened = asyncio.run(app.on_open_dashboard(SimpleNamespace(payload={"id": "d7"})))
        assert opened == {"opened": False}
        chat.toast.assert_awaited_once()
        chat.sidebar.set_elements.assert_not_awaited()

    def test_other_results_open_nothing(self, chat):
        result = app.ToolResult(
            call_id="c", tool_name="execute_sql_query", text="{}", binaries=[], content="{}"
        )
        assert asyncio.run(app._show_dashboard(result, provenance_record())) is None
        chat.sidebar.set_title.assert_not_awaited()
