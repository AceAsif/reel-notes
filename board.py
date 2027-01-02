"""The actions board: a small web page on this PC (localhost only) that shows your open
actions, your Pick 3 for the week and what you finished this week.

It runs inside the bot process (bot.py starts it). It has no Telegram code and no logic of
its own: every button calls the same processor functions as /done, /triage Drop and /week.
"""
import json
import os
import sys
import threading
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import processor

HOST = "127.0.0.1"                 # never 0.0.0.0: the board must not be reachable from other devices
PORT = int(os.getenv("BOARD_PORT", "47322"))   # tray.py reads the same setting for "Open board"
PAGE = Path(__file__).resolve().parent / "board.html"
DISCONNECTS = (ConnectionAbortedError, ConnectionResetError, BrokenPipeError)


def card(a: dict) -> dict:
    """What the page needs for one open action."""
    path = a["path"]
    source = processor.note_source(path)
    return {"id": processor.action_id(a), "action": a["action"], "title": a["title"],
            "age": processor.action_age(a), "tags": processor.read_tags(path),
            "url": source if source.startswith(("http://", "https://")) else "", "file": path.name}


def board_data() -> dict:
    """The three columns. Open = oldest first, without the picks (they have their own column).
    Pick 3 = the same picks /week shows. Done = the last 7 days, like /done week."""
    if not processor.notes_ready():
        return {"error": processor.notes_missing_text()}
    actions = processor.open_actions()
    picks = set(processor.week_picks())
    open_ = sorted((a for a in actions if processor.action_id(a) not in picks),
                   key=lambda a: (a["path"].name, a["line"]))
    done = processor.done_actions(date.today() - timedelta(days=6))
    folders = {p.name: p for _, p in processor._note_files()}
    for d in done:
        source = processor.note_source(folders[d["file"]]) if d["file"] in folders else ""
        d["url"] = source if source.startswith(("http://", "https://")) else ""
    return {"open": [card(a) for a in open_],
            "picks": [card(a) for a in actions if processor.action_id(a) in picks],
            "done": done, "picks_max": processor.PICKS_MAX}


GONE = "This action is already done or skipped. The board is up to date now."


def do_action(what: str, aid: str) -> tuple[bool, str]:
    """A button on a card. Same calls as the Telegram buttons, so notes and state stay in step."""
    found = processor.find_action(aid)
    if found is None:
        return False, GONE
    number, action = found
    if what == "done":                    # like the ✅ Done button under a nudge
        processor.complete_actions([number], "x")
        processor.remove_reminder(aid)
        return True, f"Done: {action['action']}"
    if what == "drop":                    # like 🗑 Drop in /triage (/undo puts it back)
        processor.skip_with_undo([aid], True)
        return True, f"Dropped: {action['action']}. /undo in Telegram puts it back."
    picked = processor.toggle_pick(aid)   # like a tap in /week
    if picked is None:
        return False, (f"Pick 3 is full: you already picked {processor.PICKS_MAX} for this week. "
                       "Nothing changed. Finish or unpick one first.")
    return True, ("Picked for this week: " if picked else "Removed from Pick 3: ") + action["action"]


def open_note(name: str) -> tuple[bool, str]:
    """Open a note file in its default app. Only a real note's file name is accepted."""
    path = next((p for _, p in processor._note_files() if p.name == name), None)
    if path is None:
        return False, "I could not find that note any more."
    os.startfile(path)
    return True, f"Opened {name}"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):         # keep bot.log free of one line per request
        pass

    def send(self, code: int, body: bytes, kind: str = "application/json") -> None:
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, data: dict, code: int = 200) -> None:
        self.send(code, json.dumps(data, default=str).encode("utf-8"))

    def safe_host(self) -> bool:
        """Only this PC's own address. Stops a web page using a fake DNS name to reach the board."""
        port = self.server.server_address[1]
        return self.headers.get("Host", "") in (f"{HOST}:{port}", f"localhost:{port}")

    def do_GET(self):
        if not self.safe_host():
            return self.send(403, b"Forbidden", "text/plain")
        if self.path == "/":
            return self.send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        if self.path == "/api/board":
            try:
                data = board_data()
            except OSError:               # notes folder went away mid-read (Drive)
                data = {"error": processor.notes_missing_text()}
            return self.send_json(data)   # outside the try: a dropped page is not a notes problem
        self.send(404, b"Not found", "text/plain")

    def do_POST(self):
        # The custom header makes a browser block a POST from any other site (CORS preflight).
        if not self.safe_host() or self.headers.get("X-Board") != "1":
            return self.send(403, b"Forbidden", "text/plain")
        what = self.path.removeprefix("/api/")
        try:
            body = json.loads(self.rfile.read(min(max(0, int(self.headers.get("Content-Length") or 0)), 10_000)))
            arg = str(body.get("id") or body.get("file") or "")
            int(body.get("to") or 0)                 # a bad slot number is a bad request
        except (ValueError, TypeError, AttributeError):
            return self.send_json({"ok": False, "message": "Bad request."}, 400)
        try:
            if what in ("done", "drop", "pick"):
                with processor._write_lock:   # Telegram can't reorder /todo between lookup and change
                    ok, message = do_action(what, arg)
            elif what == "order":           # a pick dragged to another slot
                ok = processor.move_pick(arg, int(body.get("to") or 0))
                message = "Pick 3 order saved." if ok else GONE
            elif what == "open-note":
                ok, message = open_note(arg)
            else:
                return self.send(404, b"Not found", "text/plain")
        except OSError:                   # notes folder not reachable: nothing was changed
            ok, message = False, processor.notes_missing_text()
        self.send_json({"ok": ok, "message": message})


class Server(ThreadingHTTPServer):
    allow_reuse_address = False    # on Windows reuse would let a second copy share the port silently
    daemon_threads = True

    def handle_error(self, request, client_address):
        if isinstance(sys.exc_info()[1], DISCONNECTS):   # browser dropped the page mid-load
            return
        super().handle_error(request, client_address)


def start(port: int = PORT) -> ThreadingHTTPServer | None:
    """Serve the board in a background thread. A busy port is logged; the bot keeps running."""
    try:
        server = Server((HOST, port), Handler)
    except OSError as exc:
        print(f"Actions board not started (port {port} busy?): {exc!r}", flush=True)
        return None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"Actions board: http://{HOST}:{server.server_address[1]}", flush=True)
    return server
