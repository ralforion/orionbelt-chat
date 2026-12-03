// SPDX-FileCopyrightText: RALFORION d.o.o.
//
// SPDX-License-Identifier: BUSL-1.1

// Dashboard: query results drawn by Perspective, laid out by the model.
//
// Shown in the side pane by `_open_in_side_pane` in orionbelt_chat/app.py,
// which titles the pane. Its props are built by `dashboard_props` in
// orionbelt_chat/dashboards.py:
//   id           the dashboard's id in this chat (d1, ...), which its card opens it by
//   revision     which of the model's drawings of it this is
//   title        the dashboard's title (the pane shows it)
//   tables       {id: {schema, data, rows, truncated, source, query}}: a kept
//                query result, its rows one list per column
//   views        [{table, config}]: a viewer per view; `config` is the
//                <perspective-viewer> restore() argument, or a Graph's layout
//   save_action  the action that keeps a view the user changed by hand
//   perspective  {cdn, version}: where Perspective loads from
//   network      {cdn, version}: where vis-network loads from, for Graph views
//   provenance   the AI Act Art. 50(2) record; `caption` is its visible half
//
// The rows are the query's own, kept by the app; only the layout is the
// model's, or the user's once they change a view. Perspective loads on first
// use and is shared by every dashboard on the page: one WebAssembly worker, a
// table per result for each dashboard.
//
// Each view's title names the result it draws, "Orders by region (r2)", the
// id the model and the user both call it by. It is added here, for the
// screen only, and taken off again before a layout is saved back. Under the
// views each result has a line of its own, which opens its rows, as the query
// returned them, in a data grid: what every chart above it was drawn from.
//
// A Graph view draws its rows as links, with vis-network: config.columns are
// [source, target, link label?]. Its rows come from the same Perspective
// table, through a view with the layout's filter and sort, so a graph and a
// grid of one result agree on what passes a filter.

import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { useCallback, useEffect, useRef, useState } from "react";

const THEMES = { light: "Pro Light", dark: "Pro Dark" };
// One view fills the pane's height; more are stacked, or side by side once
// the pane is dragged wide enough.
const VIEW_HEIGHT = 400;
const SOLE_VIEW_HEIGHT = "max(400px, calc(100vh - 230px))";
// What of a viewer's saved state is its layout; VIEW_CONFIG_KEYS in
// orionbelt_chat/dashboards.py keeps the same, and no more, on the server.
const LAYOUT_KEYS = [
  "plugin",
  "plugin_config",
  "columns_config",
  "title",
  "group_by",
  "split_by",
  "columns",
  "aggregates",
  "filter",
  "filter_op",
  "sort",
  "expressions",
  "windows",
  "group_rollup_mode",
  "split_rollup_mode",
  "group_by_depth",
];
// A change is saved once the user has stopped making it for this long.
const SAVE_DELAY_MS = 800;
const GRAPH = "Graph";
// Links a graph draws at most: past this it is a tangle, and slow to lay out.
const MAX_LINKS = 1000;
// Longest label drawn on a node or a link; the tooltip has all of it.
const LABEL_LENGTH = 40;
// An IRI, "http://example.org/onto#Person", or a blank node, "_:b0".
const RESOURCE = /^([A-Za-z][A-Za-z0-9+.-]*:\S+|_:\S+)$/;

// import() by way of Function: this file is compiled with sucrase's imports
// transform, which would turn a literal import() into a require() of the
// element's own scope, where Perspective is not.
const importModule = new Function("url", "return import(url)");

function addStylesheet(href) {
  if (document.querySelector(`link[data-perspective="${href}"]`)) return;
  const link = document.createElement("link");
  link.rel = "stylesheet";
  link.crossOrigin = "anonymous";
  link.href = href;
  link.dataset.perspective = href;
  document.head.appendChild(link);
}

function loadPerspective({ cdn, version }) {
  const cache = (window.__orionbeltPerspective ??= {});
  const key = `${cdn}@${version}`;
  if (!cache[key]) {
    const pkg = (name, path) => `${cdn}/@perspective-dev/${name}@${version}/dist/${path}`;
    cache[key] = (async () => {
      addStylesheet(pkg("viewer", "css/themes.css"));
      // The viewer first: the plugins register themselves with it.
      await importModule(pkg("viewer", "cdn/perspective-viewer.js"));
      const [client] = await Promise.all([
        importModule(pkg("client", "cdn/perspective.js")),
        importModule(pkg("viewer-datagrid", "cdn/perspective-viewer-datagrid.js")),
        importModule(pkg("viewer-charts", "cdn/perspective-viewer-charts.js")),
        importModule(pkg("viewer-summary", "cdn/perspective-viewer-summary.js")),
      ]);
      return client.default.worker();
    })();
    // A failed load is tried again by the next dashboard, not remembered.
    cache[key].catch(() => delete cache[key]);
  }
  return cache[key];
}

function loadNetwork({ cdn, version }) {
  const cache = (window.__orionbeltVisNetwork ??= {});
  const key = `${cdn}@${version}`;
  if (!cache[key]) {
    // The standalone build carries its own styles (the tooltip's).
    cache[key] = importModule(`${cdn}/vis-network@${version}/standalone/esm/vis-network.min.js`);
    cache[key].catch(() => delete cache[key]);
  }
  return cache[key];
}

function isDark() {
  return document.documentElement.classList.contains("dark");
}

function pageTheme() {
  return isDark() ? THEMES.dark : THEMES.light;
}

const isGraph = (view) => view.config.plugin === GRAPH;

function clip(text) {
  return text.length > LABEL_LENGTH ? `${text.slice(0, LABEL_LENGTH - 1)}…` : text;
}

// "Person" for http://example.org/onto#Person.
function localName(iri) {
  const name = iri.slice(Math.max(iri.lastIndexOf("#"), iri.lastIndexOf("/")) + 1);
  return name || iri;
}

// A cell as text, for a node or a link; null when unbound. Perspective hands
// dates over as epoch milliseconds.
function cellText(value, type) {
  if (value === null || value === undefined) return null;
  if (type === "date") return new Date(value).toISOString().slice(0, 10);
  if (type === "datetime") return new Date(value).toISOString();
  return String(value);
}

// Nodes and links of a Graph view from its rows. Each distinct value is one
// node, as each RDF term is, sized by how many links it has, so the hubs
// still read with the whole graph in view. Where the sources are IRIs, as a
// CONSTRUCT's subjects are, a target that is neither an IRI nor a source is
// a literal, drawn as a box of text; where they are names, all are things.
function graphData(rows, columns, schema) {
  const [source, target, label] = columns;
  const text = (column, i) => cellText(rows[column][i], schema[column]);
  const degree = new Map();
  const sources = new Set();
  const edges = [];
  let links = 0;
  for (let i = 0; i < (rows[source]?.length ?? 0); i++) {
    const from = text(source, i);
    const to = text(target, i);
    if (from === null || to === null) continue;
    links += 1;
    if (edges.length === MAX_LINKS) continue;
    const name = label ? text(label, i) : null;
    for (const node of [from, to]) degree.set(node, (degree.get(node) ?? 0) + 1);
    sources.add(from);
    edges.push(
      name === null
        ? { from, to }
        : {
            from,
            to,
            label: clip(RESOURCE.test(name) ? localName(name) : name),
            title: name,
          },
    );
  }
  const literals = [...sources].every((id) => RESOURCE.test(id));
  const shown = [...degree].map(([id, value]) => {
    const thing = !literals || sources.has(id) || RESOURCE.test(id);
    return {
      id,
      value,
      label: clip(thing ? localName(id) : id),
      title: id,
      group: thing ? "thing" : "literal",
    };
  });
  return { nodes: shown, edges, links };
}

function networkOptions() {
  const dark = isDark();
  const text = dark ? "#e5e7eb" : "#1f2937";
  const muted = dark ? "#9ca3af" : "#6b7280";
  const accent = dark ? "#4275DE" : "#3560C4";
  const page = getComputedStyle(document.body).backgroundColor;
  return {
    nodes: {
      font: { color: text },
      borderWidth: 1,
      // By links: a hub's label stays legible with the whole graph in view,
      // and the rest come into view as the user zooms in.
      scaling: {
        min: 5,
        max: 22,
        label: { enabled: true, min: 11, max: 26, drawThreshold: 3, maxVisible: 30 },
      },
    },
    edges: {
      arrows: { to: { enabled: true, scaleFactor: 0.5 } },
      color: { color: muted, highlight: accent, hover: accent },
      font: { color: muted, size: 11, strokeWidth: 3, strokeColor: page },
      width: 1,
    },
    groups: {
      thing: {
        shape: "dot",
        color: {
          background: accent,
          border: accent,
          highlight: { background: "#00B8D4", border: "#00B8D4" },
          hover: { background: "#00B8D4", border: "#00B8D4" },
        },
      },
      literal: {
        shape: "box",
        margin: 6,
        color: {
          background: dark ? "#1f2937" : "#f3f4f6",
          border: dark ? "#4b5563" : "#d1d5db",
          highlight: { background: dark ? "#374151" : "#e5e7eb", border: accent },
          hover: { background: dark ? "#374151" : "#e5e7eb", border: accent },
        },
      },
    },
    physics: {
      solver: "forceAtlas2Based",
      forceAtlas2Based: { gravitationalConstant: -40, springLength: 50, avoidOverlap: 0.4 },
      stabilization: { iterations: 300 },
    },
    interaction: { hover: true, tooltipDelay: 150 },
  };
}

// Draws a Graph view into `box`; returns the network, to destroy.
async function drawGraph(vis, box, table, view, schema) {
  const shown = await table.view({
    columns: view.config.columns,
    filter: view.config.filter ?? [],
    sort: view.config.sort ?? [],
  });
  let rows;
  try {
    rows = await shown.to_columns();
  } finally {
    await shown.delete();
  }
  const data = graphData(rows, view.config.columns, schema);
  const network = new vis.Network(box, data, networkOptions());
  keepInView(network);
  return { network, data };
}

// The layout goes on settling after vis's first fit, and the pane can be
// resized: keep the whole graph in view until the user zooms or drags.
function keepInView(network) {
  let touched = false;
  const fit = () => {
    if (!touched) network.fit();
  };
  network.on("zoom", () => (touched = true));
  network.on("dragStart", () => (touched = true));
  network.on("stabilized", fit);
  network.on("resize", fit);
}

// "Orders by region (r2)", or "r2" for an untitled view.
function shownTitle(title, resultId) {
  return title ? `${title} (${resultId})` : resultId;
}

function baseTitle(title, resultId) {
  const suffix = ` (${resultId})`;
  if (title === resultId) return null;
  return typeof title === "string" && title.endsWith(suffix)
    ? title.slice(0, -suffix.length)
    : title;
}

// A viewer's saved state as the layout the server keeps, its title as given.
function layoutOf(saved, resultId) {
  const layout = {};
  for (const key of LAYOUT_KEYS) if (saved[key] !== undefined) layout[key] = saved[key];
  layout.title = baseTitle(layout.title, resultId);
  return layout;
}

export default function Dashboard() {
  const viewers = useRef([]);
  // A Graph view's drawing area, where a viewer would be.
  const graphBoxes = useRef([]);
  const tablesById = useRef({});
  const inspector = useRef(null);
  // Settles once the rows grid has let go of its view on a table.
  const inspectorReleased = useRef(Promise.resolve());
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);
  // The result whose rows are open, if any.
  const [inspecting, setInspecting] = useState(null);
  // Per Graph view, what it draws: "1,000 of 1,234 links".
  const [graphNotes, setGraphNotes] = useState({});

  useEffect(() => {
    let live = true;
    let disposed = false;
    const tables = [];
    const listening = new AbortController();
    const timers = [];
    // Kept here, not read from the refs at the end: React clears callback
    // refs before it runs this effect's cleanup, and a viewer not deleted
    // keeps its WebAssembly memory, and its view on the table, for good.
    const shownViewers = [...viewers.current];
    const shownBoxes = [...graphBoxes.current];
    const networks = [];
    // Per view, its save, and which views have a change waiting out SAVE_DELAY_MS.
    const saves = [];
    const pending = new Set();

    // Set up below; cleanup waits for it to settle.
    let setup = Promise.resolve();

    // Setup is let finish first: closed while Perspective loads or a table is
    // made, the table would otherwise arrive after everything was released,
    // and stay. It stops at its next step, and what it made is released here.
    // Changes still waiting are saved next, while their viewers can still say
    // what they show; then the graphs, and the viewers, which hold views on
    // the tables; then the tables. Closing the pane or switching dashboards right after a
    // change would otherwise lose it, for the server and the model alike.
    const dispose = () => {
      if (disposed) return;
      disposed = true;
      timers.forEach(clearTimeout);
      setup
        .then(() => Promise.allSettled([...pending].map((i) => saves[i]())))
        .then(() => {
          for (const network of networks) network.destroy();
        })
        .then(() =>
          Promise.all([
            ...[...shownViewers, inspector.current]
              .filter(Boolean)
              .map((v) => v.delete().catch(() => {})),
            inspectorReleased.current,
          ]),
        )
        .then(() => Promise.all(tables.map((t) => t.delete().catch(() => {}))));
    };

    // Checks `live` after every wait, and stops once the dashboard is gone.
    setup = (async () => {
      const [worker, vis] = await Promise.all([
        loadPerspective(props.perspective),
        props.views.some(isGraph) ? loadNetwork(props.network) : null,
      ]);
      const made = {};
      for (const [id, t] of Object.entries(props.tables)) {
        if (!live) return;
        const table = await worker.table(t.schema);
        tables.push(table);
        if (!live) return;
        await table.update(t.data);
        made[id] = table;
      }
      if (!live) return;
      tablesById.current = made;
      const notes = {};
      await Promise.all(
        props.views.map(async (view, i) => {
          if (isGraph(view)) {
            const { network, data } = await drawGraph(
              vis,
              shownBoxes[i],
              made[view.table],
              view,
              props.tables[view.table].schema,
            );
            networks.push(network);
            if (!live) return;
            const links = `${data.links.toLocaleString()} ${data.links === 1 ? "link" : "links"}`;
            notes[i] =
              data.edges.length < data.links
                ? `first ${data.edges.length.toLocaleString()} of ${links}`
                : links;
            return;
          }
          const viewer = shownViewers[i];
          await viewer.load(made[view.table]);
          await viewer.restore({
            ...view.config,
            title: shownTitle(view.config.title, view.table),
            theme: pageTheme(),
            settings: false,
          });
        }),
      );
      if (!live) return;
      setGraphNotes(notes);
      setLoading(false);
      // From here on a change is the user's: save it back, so the dashboard
      // reopens as they left it and the model hears of it. Compared with what
      // was last saved, so a theme switch or the settings panel saves nothing.
      // Part of setup, so cleanup waits for it too: a viewer is not deleted
      // while it is still being asked what it shows.
      await Promise.all(
        props.views.map(async (view, i) => {
          // A graph's layout is the model's alone: nothing in it to change by hand.
          if (isGraph(view)) return;
          const viewer = shownViewers[i];
          let last = JSON.stringify(layoutOf(await viewer.save(), view.table));
          saves[i] = async () => {
            pending.delete(i);
            const layout = layoutOf(await viewer.save(), view.table);
            const json = JSON.stringify(layout);
            if (json === last) return;
            last = json;
            await callAction({
              name: props.save_action,
              payload: { id: props.id, revision: props.revision, view: i, config: layout },
            }).catch(() => {});
          };
          const changed = () => {
            if (disposed) return;
            pending.add(i);
            clearTimeout(timers[i]);
            timers[i] = setTimeout(saves[i], SAVE_DELAY_MS);
          };
          for (const event of ["perspective-config-update", "perspective-column-style-change"]) {
            viewer.addEventListener(event, changed, { signal: listening.signal });
          }
        }),
      );
    })().catch((e) => {
      if (live) {
        setError(String(e?.message ?? e));
        setLoading(false);
      }
    });

    const observer = new MutationObserver(() => {
      for (const v of shownViewers) v?.restore({ theme: pageTheme() }).catch(() => {});
      for (const network of networks) network.setOptions(networkOptions());
    });
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });

    return () => {
      live = false;
      listening.abort();
      observer.disconnect();
      dispose();
    };
  }, []);

  // The grid for the result whose rows are open: the same table the views
  // draw, so its rows are not loaded twice. Let go when the dialog closes,
  // and before the tables when the dashboard goes (see dispose).
  const inspectorRef = useCallback(
    (el) => {
      if (inspector.current && inspector.current !== el) {
        inspectorReleased.current = inspector.current.delete().catch(() => {});
      }
      inspector.current = el;
      const table = inspecting && tablesById.current[inspecting];
      if (!el || !table) return;
      el.load(table)
        .then(() =>
          el.restore({
            plugin: "Datagrid",
            title: inspecting,
            theme: pageTheme(),
            settings: false,
          }),
        )
        .catch((e) => setError(String(e?.message ?? e)));
    },
    [inspecting],
  );

  const notes = Object.entries(props.tables).map(([id, t]) => {
    const rows = `${t.rows.toLocaleString()} ${t.rows === 1 ? "row" : "rows"}`;
    const size = t.truncated ? `first ${rows} of a larger result` : rows;
    return { id, text: `${id} · ${t.source || "query"} · ${size}`, query: t.query };
  });
  const open = notes.find((note) => note.id === inspecting);

  return (
    <div
      className="flex flex-col gap-2 w-full"
      data-ai-generated="true"
      data-ai-provenance={JSON.stringify(props.provenance)}
      data-dashboard-id={props.id}
    >
      {error ? (
        <div className="text-sm text-red-500">Could not draw the dashboard: {error}</div>
      ) : null}
      <div
        className="grid gap-3"
        style={{ gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 420px), 1fr))" }}
      >
        {props.views.map((view, i) => (
          <div
            key={i}
            className="relative rounded-md border overflow-hidden"
            style={{ height: props.views.length === 1 ? SOLE_VIEW_HEIGHT : VIEW_HEIGHT }}
          >
            {isGraph(view) ? (
              <>
                <div className="absolute inset-x-0 top-0 flex items-baseline justify-between gap-2 px-3 py-1.5 text-sm">
                  <span className="truncate">{shownTitle(view.config.title, view.table)}</span>
                  <span className="shrink-0 text-xs text-muted-foreground">{graphNotes[i]}</span>
                </div>
                <div
                  ref={(el) => (graphBoxes.current[i] = el)}
                  style={{ position: "absolute", inset: "32px 0 0 0" }}
                />
              </>
            ) : (
              <perspective-viewer
                ref={(el) => (viewers.current[i] = el)}
                style={{ position: "absolute", inset: 0 }}
              />
            )}
            {loading && !error ? (
              <div className="absolute inset-0 flex items-center justify-center text-sm text-muted-foreground">
                Loading…
              </div>
            ) : null}
          </div>
        ))}
      </div>
      <div className="flex flex-col text-xs text-muted-foreground">
        {notes.map((note) => (
          <button
            key={note.id}
            type="button"
            title={
              note.query ? `${note.query}\n\nClick to show the rows` : "Click to show the rows"
            }
            disabled={loading || !!error}
            onClick={() => setInspecting(note.id)}
            className="w-fit text-left underline decoration-dotted underline-offset-2 hover:text-foreground disabled:no-underline"
          >
            {note.text}
          </button>
        ))}
        <span>{props.caption}</span>
      </div>
      <Dialog open={!!open} onOpenChange={(isOpen) => !isOpen && setInspecting(null)}>
        {open ? (
          <DialogContent className="max-w-5xl w-[90vw]">
            <DialogHeader>
              <DialogTitle>{open.text}</DialogTitle>
              <DialogDescription>
                The rows as the query returned them: what the charts on this result are drawn from.
              </DialogDescription>
            </DialogHeader>
            {open.query ? (
              <pre className="max-h-32 overflow-auto rounded-md bg-muted p-2 text-xs whitespace-pre-wrap">
                {open.query}
              </pre>
            ) : null}
            <div className="relative rounded-md border overflow-hidden" style={{ height: "60vh" }}>
              <perspective-viewer ref={inspectorRef} style={{ position: "absolute", inset: 0 }} />
            </div>
          </DialogContent>
        ) : null}
      </Dialog>
    </div>
  );
}
