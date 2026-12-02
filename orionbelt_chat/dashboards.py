"""Dashboards of query results, drawn in the browser by Perspective.

The rows a query returns pass through this app on their way to the model. A
result that holds a table is kept for the chat session under a short id
(``r1``, ``r2``, ...), and that id is added to what the model reads. To chart
it, the model calls ``show_dashboard`` with the id and a layout for each view.
The rows never go through the model a second time: a chart shows exactly the
numbers the query returned, and drawing one costs the model a few lines of
JSON instead of re-typing every row as tool arguments.

Perspective (https://perspective-dev.github.io) runs in the browser as
WebAssembly. It gets the kept rows and the model's layout, and the user can
re-pivot, filter or switch the chart type there without another turn. A
dashboard opens in the side pane, next to the chat; a card in the chat opens
it again.

Two result shapes are recognised, whichever server sends them:

- rows as objects: ``{"columns": ["region"], "data": [{"region": "EU"}]}``
  (OrionBelt Analytics ``execute_sql_query``)
- rows as arrays: ``{"columns": [{"name": "region", "type": "string"}],
  "rows": [["EU"]]}`` (OrionBelt Semantic Layer ``execute_query``)
"""

import json
import logging
import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Any, Literal

import chainlit as cl
from pydantic import BaseModel, ConfigDict, Field
from pydantic_ai import ModelRetry, ToolReturn
from pydantic_ai.toolsets import FunctionToolset

from .provenance import NOTICE

logger = logging.getLogger(__name__)

SHOW_DASHBOARD_TOOL = "show_dashboard"
#: Added to a tabular tool result, so the model can name it in a view.
RESULT_ID_KEY = "chat_result_id"
#: Key of the validated layout in the show_dashboard result's metadata.
DASHBOARD_SPEC = "orionbelt_dashboard"
#: The custom element in ``public/elements`` that draws a dashboard.
DASHBOARD_ELEMENT = "Dashboard"
#: Starts the side pane's title over a dashboard. public/header.js closes any
#: pane a pill did not ask for, and lets one titled like this stay open.
PANE_TITLE_PREFIX = "Dashboard · "
#: The custom element that stands for a dashboard in the chat.
DASHBOARD_CARD = "DashboardCard"
#: The action the card calls to open its dashboard in the side pane again.
OPEN_DASHBOARD_ACTION = "open_dashboard"
#: The ``@perspective-dev/*`` release the element loads. The plugin names,
#: aggregates and filter operators below were checked against this engine.
PERSPECTIVE_VERSION = "5.10.0"

#: Rows kept per result. Every kept row goes to the browser with the
#: dashboard, and stays in the session's memory until evicted.
MAX_ROWS = 20_000
#: Results kept per chat; the oldest goes first.
MAX_RESULTS = 10
#: Dashboards a card can open again. Each holds on to the rows it draws, even
#: once its results are no longer kept.
MAX_DASHBOARDS = 10

_SESSION_KEY = "dashboard_results"

ColumnType = Literal["string", "integer", "float", "boolean", "date", "datetime"]

Plugin = Literal[
    "Datagrid",
    "Y Bar",
    "X Bar",
    "Y Line",
    "Y Area",
    "Y Scatter",
    "X/Y Line",
    "X/Y Scatter",
    "Heatmap",
    "Treemap",
    "Sunburst",
    "OHLC",
    "Candlestick",
]

Aggregate = Literal[
    "sum",
    "avg",
    "mean",
    "count",
    "distinct count",
    "min",
    "max",
    "median",
    "stddev",
    "var",
    "first",
    "last",
    "any",
    "unique",
    "dominant",
    "high",
    "low",
    "high minus low",
    "last minus first",
    "sum abs",
    "abs sum",
    "sum or zero",
    "pct sum parent",
    "pct sum total",
    "join",
]
#: Aggregates that read a second column: ``["weighted mean", "quantity"]``.
ColumnAggregate = Literal["weighted mean", "max by", "min by"]

FilterOp = Literal[
    "==",
    "!=",
    ">",
    ">=",
    "<",
    "<=",
    "contains",
    "not contains",
    "begins with",
    "ends with",
    "in",
    "not in",
    "is null",
    "is not null",
]

SortDir = Literal[
    "asc", "desc", "col asc", "col desc", "asc abs", "desc abs", "col asc abs", "col desc abs"
]

Scalar = str | int | float | bool

# Perspective's `integer` is 32-bit and wraps silently past it; wider integers
# are sent as `float`, exact up to 2**53, and as text beyond that.
_INT32 = range(-(2**31), 2**31)
_EXACT_FLOAT = 2**53

_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_DATETIME = re.compile(
    r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?", re.IGNORECASE
)


# ── Tables out of tool results ─────────────────────────────────────────────


@dataclass(frozen=True)
class Table:
    """A query result as Perspective takes it: a schema and one list per column."""

    schema: dict[str, ColumnType]
    data: dict[str, list[Any]]
    row_count: int
    #: Rows past MAX_ROWS were left out.
    truncated: bool
    #: The tool that returned it.
    source: str = ""


def read_table(value: Any) -> Table | None:
    """The table in a tool result, or None when it holds none.

    A result with no rows holds none: there is nothing to draw.
    """
    if isinstance(value, str):
        if not value.lstrip().startswith("{"):
            return None
        try:
            value = json.loads(value)
        except ValueError:
            return None
    if not isinstance(value, dict):
        return None

    names, declared = _column_names(value.get("columns"))
    if not names:
        return None
    rows = value.get("data", value.get("rows"))
    if not isinstance(rows, list) or not rows:
        return None

    kept = rows[:MAX_ROWS]
    columns: dict[str, list[Any]] = {name: [] for name in names}
    for row in kept:
        if isinstance(row, dict):
            cells = [row.get(name) for name in names]
        elif isinstance(row, list) and len(row) == len(names):
            cells = row
        else:
            return None
        for name, cell in zip(names, cells, strict=True):
            columns[name].append(cell)

    schema: dict[str, ColumnType] = {}
    for name in names:
        kind = _column_type(columns[name], declared.get(name))
        schema[name] = kind
        columns[name] = [_coerce(cell, kind) for cell in columns[name]]
    return Table(schema, columns, len(kept), truncated=len(rows) > len(kept))


def _column_names(columns: Any) -> tuple[list[str], dict[str, str]]:
    """Column names, and the type each declares, from a result's ``columns``.

    Empty when they are not a list of names or of ``{"name": ...}`` objects,
    or when a name repeats: a table cannot hold two columns of one name.
    """
    if not isinstance(columns, list):
        return [], {}
    names: list[str] = []
    declared: dict[str, str] = {}
    for column in columns:
        if isinstance(column, str):
            name = column
        elif isinstance(column, dict) and isinstance(column.get("name"), str):
            name = column["name"]
            if isinstance(column.get("type"), str):
                declared[name] = column["type"]
        else:
            return [], {}
        names.append(name)
    if len(set(names)) != len(names):
        logger.info("Result not kept for dashboards: a column name repeats")
        return [], {}
    return names, declared


def _column_type(cells: list[Any], declared: str | None) -> ColumnType:
    """The Perspective type for a column: its declared type, else read off its cells."""
    present = [c for c in cells if c is not None]
    kind = (declared or "").strip().lower()
    if kind.startswith("decimal") or kind in ("number", "numeric", "float", "double"):
        return _numeric_type(present)
    if kind in ("integer", "int", "bigint"):
        return _numeric_type(present)
    if kind == "boolean":
        return "boolean"
    if kind in ("date", "datetime", "timestamp"):
        return _temporal_type(present) or "string"
    if kind:
        return "string"

    if not present:
        return "string"
    if all(isinstance(c, bool) for c in present):
        return "boolean"
    if all(isinstance(c, (int, float)) and not isinstance(c, bool) for c in present):
        return _numeric_type(present)
    if all(isinstance(c, str) for c in present):
        return _temporal_type(present) or "string"
    return "string"


def _numeric_type(cells: list[Any]) -> ColumnType:
    numbers = [_number(c) for c in cells]
    if all(isinstance(n, int) and n in _INT32 for n in numbers if n is not None):
        return "integer"
    if any(isinstance(n, int) and abs(n) > _EXACT_FLOAT for n in numbers):
        return "string"
    return "float"


def _temporal_type(cells: list[Any]) -> ColumnType | None:
    if not cells or not all(isinstance(c, str) for c in cells):
        return None
    if all(_DATE.fullmatch(c) for c in cells):
        return "date"
    if all(_DATE.fullmatch(c) or _DATETIME.fullmatch(c) for c in cells):
        return "datetime"
    return None


def _number(cell: Any) -> int | float | None:
    """A cell as a number; exact decimals arrive as text, so text is read too."""
    if isinstance(cell, bool):
        return int(cell)
    if isinstance(cell, int):
        return cell
    if isinstance(cell, float):
        return cell if math.isfinite(cell) else None
    if isinstance(cell, str):
        try:
            return int(cell)
        except ValueError:
            pass
        try:
            number = float(cell)
        except ValueError:
            return None
        return number if math.isfinite(number) else None
    return None


def _coerce(cell: Any, kind: ColumnType) -> Any:
    """A cell in the form its column's type takes; None where it cannot be."""
    if cell is None:
        return None
    if kind == "integer":
        return _number(cell)
    if kind == "float":
        number = _number(cell)
        return None if number is None else float(number)
    if kind == "boolean":
        return cell if isinstance(cell, bool) else None
    if kind in ("date", "datetime"):
        return cell if isinstance(cell, str) else None
    if isinstance(cell, str):
        return cell
    if isinstance(cell, (dict, list)):
        return json.dumps(cell, default=str)
    return str(cell)


# ── The session's kept results ─────────────────────────────────────────────


class ResultStore:
    """The tables this chat's tools returned, and the dashboards drawn from them."""

    def __init__(self, limit: int = MAX_RESULTS, dashboards: int = MAX_DASHBOARDS) -> None:
        self._tables: dict[str, Table] = {}
        self._dashboards: dict[str, dict[str, Any]] = {}
        self._limit = limit
        self._dashboard_limit = dashboards
        self._next = 1
        self._next_dashboard = 1

    def add(self, table: Table) -> str:
        """Keep *table*; returns its id. Past the limit the oldest is dropped."""
        result_id = f"r{self._next}"
        self._next += 1
        self._tables[result_id] = table
        _drop_oldest(self._tables, self._limit)
        return result_id

    def get(self, result_id: str) -> Table | None:
        return self._tables.get(result_id.strip())

    def ids(self) -> list[str]:
        return list(self._tables)

    def keep_dashboard(self, props: dict[str, Any]) -> str:
        """Keep a drawn dashboard's element props, to open again; returns its id."""
        dashboard_id = f"d{self._next_dashboard}"
        self._next_dashboard += 1
        self._dashboards[dashboard_id] = props
        _drop_oldest(self._dashboards, self._dashboard_limit)
        return dashboard_id

    def dashboard(self, dashboard_id: str) -> dict[str, Any] | None:
        return self._dashboards.get(dashboard_id)


def _drop_oldest(kept: dict[str, Any], limit: int) -> None:
    while len(kept) > limit:
        del kept[next(iter(kept))]


def session_results() -> ResultStore | None:
    """This chat's store, made on first use; None outside a Chainlit session."""
    try:
        store = cl.user_session.get(_SESSION_KEY)
        if store is None:
            store = ResultStore()
            cl.user_session.set(_SESSION_KEY, store)
        return store
    except Exception:  # no active session (e.g. in tests)
        return None


def keep_table(tool_name: str, value: Any, store: ResultStore | None = None) -> Any:
    """Keep the table in a tool result, and tell the model its id.

    Returns *value* with ``chat_result_id`` added first, or unchanged when it
    holds no table or there is no session to keep it in.
    """
    store = store if store is not None else session_results()
    if store is None:
        return value
    table = read_table(value)
    if table is None:
        return value
    if isinstance(value, str):
        value = json.loads(value)
    result_id = store.add(
        Table(table.schema, table.data, table.row_count, table.truncated, source=tool_name)
    )
    logger.info(
        "Kept %s result as %s (%d rows, %d columns)",
        tool_name,
        result_id,
        table.row_count,
        len(table.schema),
    )
    return {RESULT_ID_KEY: result_id, **value}


# ── The model's layout ─────────────────────────────────────────────────────
#
# Objects rather than tuples throughout: a tuple becomes a `prefixItems`
# schema, which some providers reject, and the tool definitions go out with
# every request.


class WeightedAggregate(BaseModel):
    """An aggregate that reads a second column, e.g. a mean weighted by quantity."""

    model_config = ConfigDict(extra="forbid")

    name: ColumnAggregate
    by: str = Field(description="The column it reads, e.g. the weight of a weighted mean.")


class ViewFilter(BaseModel):
    model_config = ConfigDict(extra="forbid")

    column: str
    op: FilterOp
    value: Scalar | list[Scalar] | None = Field(
        default=None, description='A list for "in" and "not in"; omitted for "is null".'
    )


class ViewSort(BaseModel):
    model_config = ConfigDict(extra="forbid")

    column: str
    order: SortDir = "asc"


class DashboardView(BaseModel):
    """One Perspective viewer over one kept query result."""

    model_config = ConfigDict(extra="forbid")

    result_id: str = Field(description="The chat_result_id of the query result to show, e.g. r1.")
    plugin: Plugin = Field(
        default="Datagrid",
        description=(
            "How to draw it. Datagrid: a table, or a pivot table with group_by/split_by. "
            "Y Bar, X Bar, Y Line, Y Area, Y Scatter: group_by is the category axis, "
            "columns the measures, split_by one series per value. X/Y Line, X/Y Scatter: "
            "columns are positional [x, y, color, size]. Heatmap: group_by along the x axis, "
            "split_by along the y axis, columns [value]. Treemap, Sunburst: group_by is the hierarchy, "
            "columns [size, color]."
        ),
    )
    title: str | None = Field(default=None, description="Title shown above the view.")
    group_by: list[str] = Field(default_factory=list, description="Columns to group rows by.")
    split_by: list[str] = Field(
        default_factory=list, description="Columns whose values become separate series/columns."
    )
    columns: list[str | None] = Field(
        default_factory=list,
        description="Columns to show, in order; positional for X/Y plugins. Empty shows all.",
    )
    aggregates: dict[str, Aggregate | WeightedAggregate] = Field(
        default_factory=dict,
        description=(
            "How each column aggregates under group_by. Default: sum for numbers, count "
            "otherwise. A date column shown as a value needs any or last to stay a date."
        ),
    )
    filter: list[ViewFilter] = Field(
        default_factory=list, description="Row filters; a row must pass all of them."
    )
    sort: list[ViewSort] = Field(default_factory=list)

    def referenced_columns(self) -> list[str]:
        named = [*self.group_by, *self.split_by, *(c for c in self.columns if c), *self.aggregates]
        named += [a.by for a in self.aggregates.values() if isinstance(a, WeightedAggregate)]
        named += [f.column for f in self.filter] + [s.column for s in self.sort]
        return named

    def viewer_config(self) -> dict[str, Any]:
        """The ``restore()`` argument for a ``<perspective-viewer>``: only what is set."""
        config: dict[str, Any] = {"plugin": self.plugin}
        if self.title:
            config["title"] = self.title
        for key in ("group_by", "split_by", "columns"):
            if getattr(self, key):
                config[key] = list(getattr(self, key))
        if self.aggregates:
            config["aggregates"] = {
                column: [agg.name, [agg.by]] if isinstance(agg, WeightedAggregate) else agg
                for column, agg in self.aggregates.items()
            }
        if self.filter:
            config["filter"] = [[f.column, f.op, f.value] for f in self.filter]
        if self.sort:
            config["sort"] = [[s.column, s.order] for s in self.sort]
        return config


def _check_view(view: DashboardView, store: ResultStore) -> Table:
    """The table *view* shows; ModelRetry naming what is wrong with it otherwise."""
    table = store.get(view.result_id)
    if table is None:
        kept = ", ".join(store.ids()) or "none"
        raise ModelRetry(
            f"There is no kept query result {view.result_id!r} (kept: {kept}). Use the "
            f"{RESULT_ID_KEY} of a query result in this chat, or run the query again."
        )
    unknown = sorted({c for c in view.referenced_columns() if c not in table.schema})
    if unknown:
        raise ModelRetry(
            f"Result {view.result_id} has no column {', '.join(map(repr, unknown))}. "
            f"Its columns: {', '.join(f'{n} ({t})' for n, t in table.schema.items())}."
        )
    return table


INSTRUCTIONS = f"""\
## Dashboards

A query result that holds a table carries a `{RESULT_ID_KEY}` (such as "r1"),
added by this chat, which keeps its rows. To chart or tabulate one or more such
results, call `{SHOW_DASHBOARD_TOOL}` with a view per chart or table, naming the
result by that id. The chat draws the views from the rows it kept, so never copy
rows into tool arguments. Use it instead of `generate_chart`, also when a tool
names `generate_chart` as the next step. The user can re-pivot, filter and
change each view afterwards, so pick a clear starting point rather than every
angle at once."""


def dashboard_toolset(
    store_for: Callable[[], ResultStore | None] | None = None,
) -> FunctionToolset[Any]:
    """The ``show_dashboard`` tool, over the results *store_for* returns.

    By default the chat session's, looked up at each call, as `keep_table`
    does: the two must meet in the same store.
    """

    async def show_dashboard(
        title: str,
        views: Annotated[list[DashboardView], Field(min_length=1, max_length=6)],
    ) -> ToolReturn:
        """Show kept query results as an interactive dashboard of charts and tables.

        Args:
            title: Dashboard title, e.g. "Revenue by region, 2024".
            views: One to six views; each draws one kept result.
        """
        store = store_for() if store_for is not None else session_results()
        if store is None:
            return ToolReturn(return_value="Error: no chat session to draw a dashboard in.")
        for view in views:
            _check_view(view, store)
        spec = {
            "title": title,
            "views": [{"result_id": v.result_id, "config": v.viewer_config()} for v in views],
        }
        shown = "; ".join(
            f"{v.result_id} as {v.plugin}" + (f" ({v.title})" if v.title else "") for v in views
        )
        return ToolReturn(
            return_value=f"Dashboard {title!r} is shown to the user: {shown}.",
            metadata={DASHBOARD_SPEC: spec},
        )

    return FunctionToolset([show_dashboard], instructions=INSTRUCTIONS)


def dashboard_props(
    spec: dict[str, Any], store: ResultStore, record: dict, cdn_url: str
) -> dict[str, Any] | None:
    """What the dashboard element needs: the layout, the rows, and the provenance.

    None when none of its results is kept any more. Each result's rows go once,
    however many views draw them.
    """
    tables: dict[str, Any] = {}
    views: list[dict[str, Any]] = []
    for view in spec.get("views", []):
        result_id = view.get("result_id", "")
        table = store.get(result_id)
        if table is None:
            continue
        tables.setdefault(
            result_id,
            {
                "schema": table.schema,
                "data": table.data,
                "rows": table.row_count,
                "truncated": table.truncated,
                "source": table.source,
            },
        )
        views.append({"table": result_id, "config": view.get("config", {})})
    if not views:
        return None
    return {
        "title": spec.get("title", ""),
        "tables": tables,
        "views": views,
        "perspective": {"cdn": cdn_url.rstrip("/"), "version": PERSPECTIVE_VERSION},
        # AI Act Art. 50(2): the layout is the model's; the rows are the query's.
        "provenance": record,
        "caption": f"{NOTICE} · {record['producer']}",
    }


def card_props(dashboard_id: str, props: dict[str, Any]) -> dict[str, Any]:
    """What the chat's card for a dashboard shows; the rows stay with the dashboard."""
    views = [
        view["config"].get("title") or f"{view['config'].get('plugin', 'View')} of {view['table']}"
        for view in props["views"]
    ]
    return {
        "id": dashboard_id,
        "title": props["title"] or "Dashboard",
        "summary": " · ".join(views),
        "action": OPEN_DASHBOARD_ACTION,
    }
