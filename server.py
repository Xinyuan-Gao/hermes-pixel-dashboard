#!/usr/bin/env python3
"""
Hermes Pixel Dashboard - Backend Server

Polls ~/.hermes/state.db for session changes and broadcasts updates
via WebSocket to the pixel art game frontend.

Usage:
    # With hermes venv (recommended):
    ~/.hermes/hermes-agent/venv/bin/python3 server.py

    # Or after: pip install aiohttp
    python3 server.py
"""

import asyncio
import json
import logging
import os
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from aiohttp import web

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)

# ── Config ───────────────────────────────────────────��──────────────────────
HERMES_HOME = Path(os.environ.get("HERMES_HOME", Path.home() / ".hermes"))
DB_PATH = HERMES_HOME / "state.db"
HOST = "127.0.0.1"
PORT = 8787
POLL_INTERVAL = 0.8  # seconds


# ── WebSocket hub ────────────────────────────────────────────────────────────
class Hub:
    def __init__(self):
        self._clients: Set[web.WebSocketResponse] = set()

    def add(self, ws: web.WebSocketResponse):
        self._clients.add(ws)

    def remove(self, ws: web.WebSocketResponse):
        self._clients.discard(ws)

    async def broadcast(self, payload: dict):
        dead = set()
        data = json.dumps(payload)
        for ws in list(self._clients):
            try:
                await ws.send_str(data)
            except Exception:
                dead.add(ws)
        for ws in dead:
            self._clients.discard(ws)

    @property
    def client_count(self):
        return len(self._clients)


hub = Hub()


# ── SQLite helpers ────────────────────────────────────────────────────────────
def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True,
                           check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def fetch_sessions(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    """Return all sessions ordered by start time."""
    cur = conn.execute("""
        SELECT
            id,
            source,
            title,
            model,
            parent_session_id,
            started_at,
            ended_at,
            input_tokens,
            output_tokens,
            cache_read_tokens,
            cache_write_tokens,
            tool_call_count,
            message_count
        FROM sessions
        ORDER BY started_at ASC
    """)
    rows = []
    for row in cur.fetchall():
        d = dict(row)
        d["total_tokens"] = (
            (d["input_tokens"] or 0)
            + (d["output_tokens"] or 0)
            + (d["cache_read_tokens"] or 0)
            + (d["cache_write_tokens"] or 0)
        )
        d["active"] = d["ended_at"] is None
        d["activity"] = fetch_activity(conn, d["id"]) if d["active"] else None
        rows.append(d)
    return rows


def fetch_activity(conn: sqlite3.Connection, session_id: str) -> Optional[str]:
    """Extract a short current-activity string from the session's latest message."""
    cur = conn.execute("""
        SELECT role, content, tool_name, tool_calls
        FROM messages
        WHERE session_id = ?
        ORDER BY timestamp DESC
        LIMIT 1
    """, (session_id,))
    row = cur.fetchone()
    if not row:
        return None

    role           = row["role"]
    tool_name      = row["tool_name"]
    tool_calls_raw = row["tool_calls"]
    content        = row["content"]

    # ── Tool result just arrived → agent is processing it ────────────
    if role == "tool" and tool_name:
        return f"◀ {tool_name}"

    # ── Assistant decided to call tool(s) ────────────────────────────
    if role == "assistant" and tool_calls_raw:
        try:
            tc = json.loads(tool_calls_raw)
            if isinstance(tc, list) and tc:
                first = tc[0]
                name = (
                    first.get("function", {}).get("name")   # OpenAI format
                    or first.get("name")                     # Anthropic format
                    or ""
                )
                # Peek at first argument for context
                args_raw = (
                    first.get("function", {}).get("arguments", "")
                    or json.dumps(first.get("input", {}))
                )
                hint = ""
                try:
                    args = json.loads(args_raw) if isinstance(args_raw, str) else args_raw
                    if isinstance(args, dict):
                        for v in args.values():
                            if isinstance(v, str) and v.strip():
                                hint = v.strip()[:28]
                                break
                except Exception:
                    pass
                if name:
                    return f"▶ {name}" + (f":  {hint}…" if hint else "")
        except Exception:
            pass

    # ── Assistant text message → show first meaningful line ──────────
    if role == "assistant" and content:
        text = content
        # content may be a JSON array of content blocks
        if isinstance(text, str) and text.lstrip().startswith("["):
            try:
                blocks = json.loads(text)
                if isinstance(blocks, list):
                    for block in blocks:
                        if isinstance(block, dict) and block.get("type") == "text":
                            text = block["text"]
                            break
            except Exception:
                pass
        if isinstance(text, str):
            for line in text.splitlines():
                line = line.strip().lstrip("#> *-").strip()
                if len(line) > 3:
                    return line[:50]

    return None


def build_tree(sessions: List[Dict]) -> Dict[str, Any]:
    """
    Return a dict describing the agent forest.
    Roots = sessions with parent_session_id IS NULL (or parent not in set).
    """
    by_id = {s["id"]: s for s in sessions}
    children: Dict[str, List[str]] = {s["id"]: [] for s in sessions}

    roots = []
    for s in sessions:
        pid = s["parent_session_id"]
        if pid and pid in by_id:
            children[pid].append(s["id"])
        else:
            roots.append(s["id"])

    return {"sessions": by_id, "children": children, "roots": roots}


# ── Poller ───────────────────────────────────────────────────────────────────
async def poller():
    """Continuously polls state.db and broadcasts diff events."""
    if not DB_PATH.exists():
        log.error("state.db not found at %s — is Hermes installed?", DB_PATH)
        return

    prev_snapshot: Dict[str, Dict] = {}

    while True:
        try:
            conn = _connect()
            sessions = fetch_sessions(conn)
            conn.close()

            current: Dict[str, Dict] = {s["id"]: s for s in sessions}
            tree = build_tree(sessions)

            events = []

            # New sessions
            for sid, s in current.items():
                if sid not in prev_snapshot:
                    events.append({"type": "session_new", "session": s})

            # Changed sessions (tokens updated, ended, or activity changed)
            for sid, s in current.items():
                if sid in prev_snapshot:
                    old = prev_snapshot[sid]
                    if (s["total_tokens"] != old["total_tokens"]
                            or s["active"] != old["active"]
                            or s.get("activity") != old.get("activity")):
                        events.append({"type": "session_update", "session": s})

            # Removed sessions (rare, but handle it)
            for sid in prev_snapshot:
                if sid not in current:
                    events.append({"type": "session_remove", "id": sid})

            if events and hub.client_count > 0:
                for ev in events:
                    await hub.broadcast(ev)

            # Always send full tree snapshot on first connect handled via REST
            prev_snapshot = current

        except Exception as e:
            log.warning("poller error: %s", e)

        await asyncio.sleep(POLL_INTERVAL)


# ── HTTP handlers ─────────────────────────────────────────────────────────────
async def handle_snapshot(request: web.Request) -> web.Response:
    """GET /api/snapshot — full current state for initial page load."""
    try:
        conn = _connect()
        sessions = fetch_sessions(conn)
        conn.close()
        tree = build_tree(sessions)
        return web.json_response(tree)
    except Exception as e:
        return web.json_response({"error": str(e)}, status=500)


async def handle_ws(request: web.Request) -> web.WebSocketResponse:
    ws = web.WebSocketResponse(heartbeat=15)
    await ws.prepare(request)
    hub.add(ws)
    log.info("WS client connected (total=%d)", hub.client_count)

    try:
        # Send full snapshot immediately on connect
        conn = _connect()
        sessions = fetch_sessions(conn)
        conn.close()
        tree = build_tree(sessions)
        await ws.send_str(json.dumps({"type": "snapshot", **tree}))

        async for msg in ws:
            pass  # client→server messages not needed currently
    except Exception as e:
        log.debug("WS error: %s", e)
    finally:
        hub.remove(ws)
        log.info("WS client disconnected (total=%d)", hub.client_count)

    return ws


async def handle_index(request: web.Request) -> web.FileResponse:
    index = Path(__file__).parent / "index.html"
    return web.FileResponse(index)


# ── App factory ───────────────────────────────────────────────────────────────
async def create_app() -> web.Application:
    app = web.Application()
    app.router.add_get("/", handle_index)
    app.router.add_get("/api/snapshot", handle_snapshot)
    app.router.add_get("/ws", handle_ws)

    # Start background poller
    asyncio.get_event_loop().create_task(poller())
    return app


if __name__ == "__main__":
    import sys

    log.info("Hermes Pixel Dashboard starting on http://%s:%d", HOST, PORT)
    log.info("Reading state from: %s", DB_PATH)

    if not DB_PATH.exists():
        log.warning(
            "WARNING: %s not found. Make sure Hermes has been run at least once.", DB_PATH
        )

    web.run_app(create_app(), host=HOST, port=PORT, print=lambda s: log.info(s))
