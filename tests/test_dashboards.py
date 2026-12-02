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


class TestStore:
    def test_ids_count_up_and_the_oldest_goes(self):
        store = ResultStore(limit=2)
        table = read_table(OBA_RESULT)
        assert [store.add(table) for _ in range(3)] == ["r1", "r2", "r3"]
        assert store.ids() == ["r2", "r3"]
        assert store.get("r1") is None

    def test_dashboards_are_kept_to_their_own_limit(self):
        store = ResultStore(dashboards=1)
        first = store.keep_dashboard({"title": "a"})
        second = store.keep_dashboard({"title": "b"})
        assert store.dashboard(first) is None
        assert store.dashboard(second) == {"title": "b"}

    def test_a_table_is_kept_and_its_id_goes_to_the_model_first(self):
        store = ResultStore()
        value = keep_table("execute_sql_query", OBA_RESULT, store)
        assert next(iter(value)) == RESULT_ID_KEY
        assert value == {RESULT_ID_KEY: "r1", **OBA_RESULT}
        assert store.get("r1").source == "execute_sql_query"

    def test_json_text_comes_back_as_data(self):
        value = keep_table("execute_query", OBSL_RESULT, ResultStore())
        assert value[RESULT_ID_KEY] == "r1"
        assert value["rows"][0][0] == "Bikes"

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
            "summary": "Revenue · Datagrid of r2",
            "action": "open_dashboard",
        }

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
    def result(title: str, store: ResultStore) -> app.ToolResult:
        returned = show_dashboard(store, title=title, views=[{"result_id": "r1"}])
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
        assert kwargs == {"key": "d1"}
        # Inline, not "side": Chainlit merges side elements with the tool lists.
        assert elements[0].name == DASHBOARD_ELEMENT
        assert elements[0].display == "inline"
        assert elements[0].props["id"] == "d1"
        assert elements[0].props["tables"]["r1"]["data"]["region"] == ["EU", "US"]

    def test_the_card_opens_it_again_in_place_of_the_last(self, chat):
        store = dashboards.session_results()
        keep_table("execute_sql_query", OBA_RESULT, store)
        asyncio.run(app._show_dashboard(self.result("Sales", store), provenance_record()))
        first = chat.sidebar.set_elements.await_args.args[0][0]

        opened = asyncio.run(app.on_open_dashboard(SimpleNamespace(payload={"id": "d1"})))
        assert opened == {"opened": True}
        assert chat.removed == [first]
        assert chat.sidebar.set_elements.await_args.kwargs == {"key": "d1"}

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
