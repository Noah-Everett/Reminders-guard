# Reminders Guard

A scoped HTTP API for Apple Reminders that restricts access to a single list. Designed for AI assistants (like [OpenClaw](https://github.com/openclaw/openclaw)) where you want your bot to manage reminders on **one specific list** without touching anything else.

## What It Does

Exposes a REST API for exactly one Apple Reminders list, enforced server-side. Your AI assistant gets full CRUD on that list and nothing else.

```
Client (OpenClaw/curl) → Reminders Guard (HTTP) → JXA/osascript → Reminders.app
```

**All operations scoped to one list** — the server won't touch reminders on any other list, regardless of what the client requests.

## Requirements

- macOS with Reminders.app
- Python 3.6+
- No external dependencies (stdlib only)

## Installation

```bash
git clone https://github.com/Noah-Everett/Reminders-guard.git
cd Reminders-guard
```

That's it. No `pip install`, no virtual env.

## Quick Start

```bash
# Generate a token
export REMINDERS_TOKEN=$(python3 -c "import secrets; print(secrets.token_hex(24))")
echo "Your token: $REMINDERS_TOKEN"

# Set the list name (must exist in Reminders.app)
export REMINDERS_LIST="MyList"

# Start the server
python3 reminders_bridge.py
```

Test it:
```bash
# Health check (no auth needed)
curl http://localhost:8787/health

# List reminders
curl -H "Authorization: Bearer $REMINDERS_TOKEN" http://localhost:8787/reminders

# Add a reminder
curl -X POST http://localhost:8787/reminders \
  -H "Authorization: Bearer $REMINDERS_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"title": "Buy milk"}'
```

## Configuration

All configuration is via environment variables:

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `REMINDERS_TOKEN` | **Yes** | — | Bearer token for authentication |
| `REMINDERS_LIST` | No | `Reminders` | Name of the Reminders list to scope to |
| `REMINDERS_HOST` | No | `127.0.0.1` | Bind address |
| `REMINDERS_PORT` | No | `8787` | Listen port |

### Bind address

By default, the server binds to `127.0.0.1` (localhost only). To allow access from other machines (e.g., over Tailscale):

```bash
export REMINDERS_HOST="0.0.0.0"
```

## API Reference

### `GET /health`

Health check. No authentication required.

```json
{
  "status": "ok",
  "list": "MyList",
  "port": 8787,
  "timestamp": "2026-02-01T12:00:00+00:00"
}
```

### `GET /reminders`

List reminders from the configured list.

**Query parameters:**
- `completed` — `true` or `false` (default: `false`)

**Response:**
```json
{
  "list": "MyList",
  "count": 2,
  "items": [
    {
      "id": "x-apple-reminder://...",
      "title": "Buy milk",
      "notes": "",
      "completed": false,
      "due": "2026-02-01T14:00:00.000Z",
      "priority": "none"
    }
  ]
}
```

### `POST /reminders`

Add a new reminder.

**Body:**
```json
{
  "title": "Buy milk",
  "notes": "From the store on Main St",
  "due_iso": "2026-02-01T14:00:00-05:00",
  "all_day": false,
  "priority": "high"
}
```

Only `title` is required. Priority values: `none`, `low`, `medium`, `high`.

**Response** (201):
```json
{
  "id": "x-apple-reminder://...",
  "title": "Buy milk"
}
```

### `POST /reminders/complete`

Mark a reminder as complete or incomplete.

**Body:**
```json
{
  "id": "x-apple-reminder://...",
  "completed": true
}
```

### `POST /reminders/update`

Update reminder properties. All fields except `id` are optional.

**Body:**
```json
{
  "id": "x-apple-reminder://...",
  "title": "Updated title",
  "notes": "Updated notes",
  "due_iso": "2026-02-02T09:00:00-05:00",
  "all_day": false,
  "priority": "medium"
}
```

### `POST /reminders/delete`

Delete a reminder from the list.

**Body:**
```json
{
  "id": "x-apple-reminder://..."
}
```

**Response:**
```json
{
  "deleted": true,
  "title": "Buy milk"
}
```

## Error Handling

| Status | Meaning |
|--------|---------|
| 200 | Success |
| 201 | Created (new reminder) |
| 400 | Bad request (missing fields, invalid JSON) |
| 401 | Unauthorized (missing or invalid token) |
| 404 | Unknown endpoint |
| 500 | Server error (JXA failure) |
| 504 | Timeout (AppleScript took too long) |

Error responses:
```json
{
  "error": "description of what went wrong"
}
```

## Usage with OpenClaw

Reminders Guard pairs naturally with [OpenClaw](https://github.com/openclaw/openclaw). Set it up so your AI assistant can manage a dedicated reminders list.

### Local setup (same machine as OpenClaw)

```bash
REMINDERS_TOKEN="your-secret-token" \
REMINDERS_LIST="Lumin" \
python3 reminders_bridge.py
```

Then use `curl` or the `exec` tool from OpenClaw to call the API at `http://localhost:8787`.

### Remote setup (e.g., Mac Mini over Tailscale)

Run the bridge on the Mac with Reminders:

```bash
REMINDERS_TOKEN="your-secret-token" \
REMINDERS_LIST="Lumin" \
REMINDERS_HOST="0.0.0.0" \
python3 reminders_bridge.py
```

Access from the remote machine via Tailscale IP:

```bash
curl -H "Authorization: Bearer your-secret-token" http://100.x.y.z:8787/reminders
```

## Running as a LaunchAgent (auto-start)

To keep the bridge running across reboots:

```bash
cat > ~/Library/LaunchAgents/com.reminders-guard.plist << EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.reminders-guard</string>
    <key>ProgramArguments</key>
    <array>
        <string>/usr/bin/python3</string>
        <string>$HOME/Reminders-guard/reminders_bridge.py</string>
    </array>
    <key>EnvironmentVariables</key>
    <dict>
        <key>REMINDERS_TOKEN</key>
        <string>YOUR_TOKEN_HERE</string>
        <key>REMINDERS_LIST</key>
        <string>Lumin</string>
        <key>REMINDERS_HOST</key>
        <string>0.0.0.0</string>
    </dict>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>
    <key>StandardOutPath</key>
    <string>/tmp/reminders-guard.log</string>
    <key>StandardErrorPath</key>
    <string>/tmp/reminders-guard.log</string>
</dict>
</plist>
EOF

launchctl load ~/Library/LaunchAgents/com.reminders-guard.plist
```

## Security

- **List scoping**: All operations are restricted to one list, enforced in every JXA call
- **Token auth**: Every request (except `/health`) requires a valid Bearer token
- **Sequential only**: The server handles one request at a time (AppleScript limitation) — no race conditions
- **Network**: Binds to `127.0.0.1` by default. Set `REMINDERS_HOST=0.0.0.0` explicitly for remote access. Use a VPN/tailnet, not the public internet.

## How It Works

Each API call generates a [JXA](https://developer.apple.com/library/archive/releasenotes/InterapplicationCommunication/RN-JavaScriptForAutomation/) (JavaScript for Automation) script that runs via `osascript`. JXA talks directly to Reminders.app through Apple's scripting bridge — no private APIs, no database hacking.

The list name is hardcoded into every JXA script, so even a malformed request can't escape to another list.

**Performance note**: Each osascript call takes 2–5 seconds due to process spawn overhead. This is fine for typical reminder management (low frequency) but not suitable for high-throughput use.

## Troubleshooting

**"JXA error: ..."**: Usually means Reminders.app needs a permission prompt. Open Reminders once, or run `osascript -l JavaScript -e 'Application("Reminders").lists()'` to trigger the dialog.

**504 Timeout**: AppleScript is slow. If it consistently times out, try opening Reminders.app first — it's faster when the app is running.

**"Reminder not found"**: The `id` field is an opaque Apple URL (`x-apple-reminder://...`). Make sure you're using the exact string returned by the list or add endpoints.

**Port conflict**: Change the port with `REMINDERS_PORT=9999`.

## License

MIT
