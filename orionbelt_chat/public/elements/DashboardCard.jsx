// SPDX-FileCopyrightText: RALFORION d.o.o.
//
// SPDX-License-Identifier: BUSL-1.1

// A dashboard's place in the chat: its title, its views, and a button that
// opens it in the side pane again.
//
// Sent with the answer by `_show_dashboard` in orionbelt_chat/app.py, its
// props built by `card_props` in orionbelt_chat/dashboards.py:
//   {id, title, summary, action}
// The rows stay with the dashboard, kept by the server for this chat; a chat
// resumed from history has none, and the server says so when asked. A
// dashboard already in the pane is left as it is, with the user's changes.

import { Button } from "@/components/ui/button";
import { LayoutDashboard } from "lucide-react";
import { useState } from "react";

export default function DashboardCard() {
  const [error, setError] = useState(null);

  const open = () => {
    const shown = document.querySelector(
      `#side-view-content [data-dashboard-id="${CSS.escape(props.id)}"]`
    );
    if (shown) {
      shown.scrollIntoView({ behavior: "smooth", block: "start" });
      return;
    }
    callAction({ name: props.action, payload: { id: props.id } })
      .then(() => setError(null))
      .catch(() => setError("Could not open the dashboard."));
  };

  return (
    <div className="flex flex-col gap-1">
      <div className="flex items-center gap-3 rounded-md border px-3 py-2 w-fit max-w-full">
        <LayoutDashboard className="h-5 w-5 shrink-0 text-muted-foreground" />
        <div className="flex flex-col min-w-0">
          <span className="text-sm font-semibold truncate">{props.title}</span>
          <span className="text-xs text-muted-foreground truncate">{props.summary}</span>
        </div>
        <Button size="sm" variant="outline" onClick={open}>
          Open
        </Button>
      </div>
      {error ? <span className="text-xs text-red-500">{error}</span> : null}
    </div>
  );
}
