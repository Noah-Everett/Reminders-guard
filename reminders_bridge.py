#!/usr/bin/env python3
"""
Reminders Guard — Scoped HTTP API for Apple Reminders.

Exposes a REST API for a single Apple Reminders list, enforced server-side.
Uses JavaScript for Automation (JXA) via osascript. Zero external dependencies.

Usage:
    REMINDERS_TOKEN=<token> python3 reminders_bridge.py
    REMINDERS_TOKEN=<token> REMINDERS_PORT=8787 REMINDERS_LIST="MyList" python3 reminders_bridge.py

Environment variables:
    REMINDERS_TOKEN   Bearer token for authentication (required)
    REMINDERS_HOST    Bind address (default: 127.0.0.1)
    REMINDERS_PORT    Listen port (default: 8787)
    REMINDERS_LIST    Reminders list name to scope to (default: Reminders)

See README.md for full documentation.
"""

import http.server
import json
import os
import signal
import subprocess
import sys
import traceback
from datetime import datetime, timezone
from urllib.parse import urlparse, parse_qs

# ── Config ──────────────────────────────────────────────────────────────

HOST = os.environ.get("REMINDERS_HOST", "127.0.0.1")
PORT = int(os.environ.get("REMINDERS_PORT", "8787"))
TOKEN = os.environ.get("REMINDERS_TOKEN", "")
LIST_NAME = os.environ.get("REMINDERS_LIST", "Reminders")
OSASCRIPT_TIMEOUT = 30  # seconds

if not TOKEN:
    print("ERROR: REMINDERS_TOKEN environment variable is required", file=sys.stderr)
    sys.exit(1)


# ── JXA helpers ─────────────────────────────────────────────────────────


def run_jxa(script: str, timeout: int = OSASCRIPT_TIMEOUT) -> str:
    """Run JavaScript for Automation via osascript and return stdout."""
    result = subprocess.run(
        ["osascript", "-l", "JavaScript", "-e", script],
        capture_output=True, text=True, timeout=timeout
    )
    if result.returncode != 0:
        err = result.stderr.strip()
        raise RuntimeError(f"JXA error: {err}")
    return result.stdout.strip()


def list_reminders(completed: bool = False) -> list:
    """List reminders from the configured list."""
    script = f'''
    (() => {{
        const app = Application("Reminders");
        const list = app.lists.byName("{LIST_NAME}");
        const rems = list.reminders.whose({{completed: {str(completed).lower()}}})();
        const result = [];
        for (let i = 0; i < rems.length; i++) {{
            const r = rems[i];
            let dueStr = null;
            try {{
                const d = r.dueDate();
                if (d) dueStr = d.toISOString();
            }} catch(e) {{}}
            let notes = null;
            try {{ notes = r.body(); }} catch(e) {{}}
            const prio = r.priority();
            let prioLabel = "none";
            if (prio >= 1 && prio <= 4) prioLabel = "high";
            else if (prio === 5) prioLabel = "medium";
            else if (prio >= 6 && prio <= 9) prioLabel = "low";
            result.push({{
                id: r.id(),
                title: r.name(),
                notes: notes || "",
                completed: r.completed(),
                due: dueStr,
                priority: prioLabel
            }});
        }}
        return JSON.stringify(result);
    }})()
    '''
    raw = run_jxa(script)
    if not raw:
        return []
    return json.loads(raw)


def add_reminder(title: str, notes: str = "", due_iso: str = None,
                 all_day: bool = False, priority: str = "none") -> dict:
    """Add a reminder. Returns {id, title}."""
    prio_map = {"none": 0, "low": 9, "medium": 5, "high": 1}
    prio_val = prio_map.get(priority, 0)

    due_js = ""
    if due_iso:
        due_js = f'props.dueDate = new Date("{due_iso}");'
        if all_day:
            due_js += '\nprops.allDayDueDate = true;'

    script = f'''
    (() => {{
        const app = Application("Reminders");
        const list = app.lists.byName("{LIST_NAME}");
        const props = {{
            name: {json.dumps(title)},
            body: {json.dumps(notes or "")},
            priority: {prio_val}
        }};
        {due_js}
        const r = app.Reminder(props);
        list.reminders.push(r);
        return JSON.stringify({{id: r.id(), title: r.name()}});
    }})()
    '''
    raw = run_jxa(script)
    return json.loads(raw)


def complete_reminder(reminder_id: str, completed: bool = True) -> dict:
    """Mark a reminder as complete or incomplete."""
    script = f'''
    (() => {{
        const app = Application("Reminders");
        const list = app.lists.byName("{LIST_NAME}");
        const rems = list.reminders.whose({{id: {json.dumps(reminder_id)}}})();
        if (rems.length === 0) throw new Error("Reminder not found");
        const r = rems[0];
        r.completed = {str(completed).lower()};
        return JSON.stringify({{id: r.id(), title: r.name(), completed: r.completed()}});
    }})()
    '''
    raw = run_jxa(script)
    return json.loads(raw)


def update_reminder(reminder_id: str, due_iso: str = None,
                    all_day: bool = False, priority: str = None,
                    title: str = None, notes: str = None) -> dict:
    """Update reminder properties."""
    updates = []
    if title is not None:
        updates.append(f'r.name = {json.dumps(title)};')
    if notes is not None:
        updates.append(f'r.body = {json.dumps(notes)};')
    if due_iso is not None:
        updates.append(f'r.dueDate = new Date("{due_iso}");')
        if all_day:
            updates.append('r.allDayDueDate = true;')
    if priority is not None:
        prio_map = {"none": 0, "low": 9, "medium": 5, "high": 1}
        updates.append(f'r.priority = {prio_map.get(priority, 0)};')

    if not updates:
        return {"error": "No update fields provided"}

    script = f'''
    (() => {{
        const app = Application("Reminders");
        const list = app.lists.byName("{LIST_NAME}");
        const rems = list.reminders.whose({{id: {json.dumps(reminder_id)}}})();
        if (rems.length === 0) throw new Error("Reminder not found");
        const r = rems[0];
        {chr(10).join("        " + u for u in updates)}
        let dueStr = null;
        try {{ const d = r.dueDate(); if (d) dueStr = d.toISOString(); }} catch(e) {{}}
        return JSON.stringify({{id: r.id(), title: r.name(), completed: r.completed(), due: dueStr}});
    }})()
    '''
    raw = run_jxa(script)
    return json.loads(raw)


def delete_reminder(reminder_id: str) -> dict:
    """Delete a reminder."""
    script = f'''
    (() => {{
        const app = Application("Reminders");
        const list = app.lists.byName("{LIST_NAME}");
        const rems = list.reminders.whose({{id: {json.dumps(reminder_id)}}})();
        if (rems.length === 0) throw new Error("Reminder not found");
        const r = rems[0];
        const name = r.name();
        app.delete(r);
        return JSON.stringify({{deleted: true, title: name}});
    }})()
    '''
    raw = run_jxa(script)
    return json.loads(raw)


# ── HTTP Server ─────────────────────────────────────────────────────────


class BridgeHandler(http.server.BaseHTTPRequestHandler):

    def log_message(self, format, *args):
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        sys.stderr.write(f"[{ts}] {args[0]}\n")

    def _send_json(self, status: int, data: dict):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self) -> dict:
        length = int(self.headers.get("Content-Length", 0))
        if length == 0:
            return {}
        return json.loads(self.rfile.read(length))

    def _check_auth(self) -> bool:
        auth = self.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            return auth[7:].strip() == TOKEN
        return False

    def _handle_error(self, e: Exception, context: str = ""):
        traceback.print_exc(file=sys.stderr)
        is_timeout = "timeout" in str(e).lower() or "1712" in str(e)
        self._send_json(504 if is_timeout else 500, {"error": str(e)})

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")
        params = parse_qs(parsed.query)

        if path == "/health":
            self._send_json(200, {
                "status": "ok",
                "list": LIST_NAME,
                "port": PORT,
                "timestamp": datetime.now(timezone.utc).isoformat()
            })
            return

        if not self._check_auth():
            self._send_json(401, {"error": "Unauthorized"})
            return

        if path == "/reminders":
            try:
                completed = params.get("completed", ["false"])[0].lower() == "true"
                items = list_reminders(completed=completed)
                self._send_json(200, {
                    "list": LIST_NAME,
                    "count": len(items),
                    "items": items
                })
            except Exception as e:
                self._handle_error(e, "list_reminders")
            return

        self._send_json(404, {"error": "Not found"})

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")

        if not self._check_auth():
            self._send_json(401, {"error": "Unauthorized"})
            return

        try:
            body = self._read_body()
        except json.JSONDecodeError as e:
            self._send_json(400, {"error": f"Invalid JSON: {e}"})
            return

        if path == "/reminders":
            title = body.get("title", "").strip()
            if not title:
                self._send_json(400, {"error": "title is required"})
                return
            try:
                result = add_reminder(
                    title=title,
                    notes=body.get("notes", ""),
                    due_iso=body.get("due_iso"),
                    all_day=body.get("all_day", False),
                    priority=body.get("priority", "none")
                )
                self._send_json(201, result)
            except Exception as e:
                self._handle_error(e, "add_reminder")
            return

        if path == "/reminders/complete":
            rid = body.get("id", "").strip()
            if not rid:
                self._send_json(400, {"error": "id is required"})
                return
            try:
                result = complete_reminder(rid, completed=body.get("completed", True))
                self._send_json(200, result)
            except Exception as e:
                self._handle_error(e, "complete_reminder")
            return

        if path == "/reminders/update":
            rid = body.get("id", "").strip()
            if not rid:
                self._send_json(400, {"error": "id is required"})
                return
            try:
                result = update_reminder(
                    reminder_id=rid,
                    due_iso=body.get("due_iso"),
                    all_day=body.get("all_day", False),
                    priority=body.get("priority"),
                    title=body.get("title"),
                    notes=body.get("notes")
                )
                self._send_json(200, result)
            except Exception as e:
                self._handle_error(e, "update_reminder")
            return

        if path == "/reminders/delete":
            rid = body.get("id", "").strip()
            if not rid:
                self._send_json(400, {"error": "id is required"})
                return
            try:
                result = delete_reminder(rid)
                self._send_json(200, result)
            except Exception as e:
                self._handle_error(e, "delete_reminder")
            return

        self._send_json(404, {"error": "Not found"})


# ── Main ────────────────────────────────────────────────────────────────


def main():
    server = http.server.HTTPServer((HOST, PORT), BridgeHandler)
    print(f"Reminders Guard listening on {HOST}:{PORT} (list: {LIST_NAME})",
          file=sys.stderr)

    def shutdown(signum=None, frame=None):
        print("\nShutting down...", file=sys.stderr)
        server.shutdown()
        sys.exit(0)

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        shutdown()


if __name__ == "__main__":
    main()
