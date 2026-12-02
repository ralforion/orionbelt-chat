// Dashboard: query results drawn by Perspective, laid out by the model.
//
// Shown in the side pane by `_open_in_side_pane` in orionbelt_chat/app.py,
// which titles the pane. Its props are built by `dashboard_props` in
// orionbelt_chat/dashboards.py:
//   id           the dashboard's id in this chat, which its card opens it by
//   title        the dashboard's title (the pane shows it)
//   tables       {id: {schema, data, rows, truncated, source}}: a kept query
//                result, its rows one list per column
//   views        [{table, config}]: a viewer per view; `config` is the
//                <perspective-viewer> restore() argument the model wrote
//   perspective  {cdn, version}: where Perspective loads from
//   provenance   the AI Act Art. 50(2) record; `caption` is its visible half
//
// The rows are the query's own, kept by the app; only the layout is the
// model's. Perspective loads on first use and is shared by every dashboard on
// the page: one WebAssembly worker, a table per result for each dashboard.

import { useEffect, useRef, useState } from "react";

const THEMES = { light: "Pro Light", dark: "Pro Dark" };
// One view fills the pane's height; more are stacked, or side by side once
// the pane is dragged wide enough.
const VIEW_HEIGHT = 400;
const SOLE_VIEW_HEIGHT = "max(400px, calc(100vh - 230px))";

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
      ]);
      return client.default.worker();
    })();
    // A failed load is tried again by the next dashboard, not remembered.
    cache[key].catch(() => delete cache[key]);
  }
  return cache[key];
}

function pageTheme() {
  return document.documentElement.classList.contains("dark") ? THEMES.dark : THEMES.light;
}

export default function Dashboard() {
  const viewers = useRef([]);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let live = true;
    let disposed = false;
    const tables = [];

    // Viewers hold views on the tables, so they go first.
    const dispose = () => {
      if (disposed) return;
      disposed = true;
      const shown = viewers.current.filter(Boolean);
      Promise.all(shown.map((v) => v.delete().catch(() => {}))).then(() =>
        Promise.all(tables.map((t) => t.delete().catch(() => {})))
      );
    };

    (async () => {
      const worker = await loadPerspective(props.perspective);
      const made = {};
      for (const [id, t] of Object.entries(props.tables)) {
        const table = await worker.table(t.schema);
        tables.push(table);
        if (!live) return dispose();
        await table.update(t.data);
        made[id] = table;
      }
      await Promise.all(
        props.views.map(async (view, i) => {
          const viewer = viewers.current[i];
          await viewer.load(made[view.table]);
          await viewer.restore({ ...view.config, theme: pageTheme(), settings: false });
        })
      );
      if (live) setLoading(false);
    })().catch((e) => {
      if (live) {
        setError(String(e?.message ?? e));
        setLoading(false);
      }
    });

    const observer = new MutationObserver(() => {
      for (const v of viewers.current) v?.restore({ theme: pageTheme() }).catch(() => {});
    });
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });

    return () => {
      live = false;
      observer.disconnect();
      dispose();
    };
  }, []);

  const notes = Object.entries(props.tables).map(([id, t]) => {
    const rows = `${t.rows.toLocaleString()} rows`;
    return `${id} · ${t.source || "query"} · ${t.truncated ? `first ${rows} of a larger result` : rows}`;
  });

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
            <perspective-viewer
              ref={(el) => (viewers.current[i] = el)}
              style={{ position: "absolute", inset: 0 }}
            />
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
          <span key={note}>{note}</span>
        ))}
        <span>{props.caption}</span>
      </div>
    </div>
  );
}
