"""System tray icon for the Reel Notes bot (Windows).

Runs bot.py in the background, restarts it if it crashes, and shows its status
as a coloured dot next to the clock:
  green = running, yellow = starting, red = stopped / crashed.
Right-click the icon for: open notes, open board, open log, restart, stop/start, quit.

Start it with:  .venv\\Scripts\\pythonw.exe tray.py   (pythonw = no console window)
"""
import ctypes
import datetime
import os
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

import pystray
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
LOG = HERE / "bot.log"
try:                       # use the same notes folder as the bot (NOTES_DIR in .env)
    from dotenv import load_dotenv
    load_dotenv(HERE / ".env")
except ImportError:
    pass
NOTES = Path(os.getenv("NOTES_DIR") or "notes")
if not NOTES.is_absolute():   # the bot runs in HERE, so a relative NOTES_DIR means HERE / it
    NOTES = HERE / NOTES
OLD_LOG = HERE / "bot.old.log"   # ends in .log, so .gitignore keeps it out of git
LOG_MAX_BYTES = 5 * 2**20
BOARD_URL = f"http://127.0.0.1:{os.getenv('BOARD_PORT', '47322')}"   # same setting as board.py
PYTHON = HERE / ".venv" / "Scripts" / "python.exe"
if not PYTHON.exists():
    PYTHON = Path(sys.executable)

STARTUP_DELAY = 30    # seconds to wait after login (Wi-Fi, Ollama)
RESTART_DELAY = 60    # seconds to wait before restarting after a crash
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

COLOURS = {"running": "#22c55e", "starting": "#eab308", "stopped": "#ef4444"}


def log(message: str) -> None:
    with LOG.open("a", encoding="utf-8") as f:
        f.write(f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {message}\n")


def rotate_log() -> None:
    """A log over 5 MB becomes bot.old.log (the one before is replaced). Call it only while the
    bot is stopped: on Windows a file that is open can't be renamed."""
    try:
        if LOG.stat().st_size > LOG_MAX_BYTES:
            os.replace(LOG, OLD_LOG)
    except OSError:
        pass                  # no log yet, or it is busy: try again at the next start


def make_image(state: str) -> Image.Image:
    """A coloured circle with a white 'R' (for Reel Notes)."""
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((4, 4, 60, 60), fill=COLOURS[state])
    draw.text((32, 32), "R", fill="white", font_size=34, anchor="mm")
    return img


class BotRunner:
    def __init__(self) -> None:
        self.proc: subprocess.Popen | None = None
        self.should_run = True
        self.state = "starting"
        self.started_at: datetime.datetime | None = None
        self.icon: pystray.Icon | None = None
        self.lock = threading.Lock()    # menu and watch thread must not start two bots

    # ---- bot process -------------------------------------------------
    def is_running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def start_bot(self) -> None:
        if self.is_running():
            return
        rotate_log()
        log("Starting bot")
        with LOG.open("a", encoding="utf-8") as logfile:   # the bot keeps its own copy of the handle
            self.proc = subprocess.Popen(
                [str(PYTHON), "-u", str(HERE / "bot.py")],
                cwd=HERE, stdout=logfile, stderr=subprocess.STDOUT,
                creationflags=NO_WINDOW,
            )
        self.started_at = datetime.datetime.now()

    def stop_bot(self) -> None:
        if self.is_running():
            log("Stopping bot")
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None
        self.started_at = None

    # ---- tray icon ---------------------------------------------------
    def set_state(self, state: str) -> None:
        if state == self.state:
            return
        self.state = state
        if self.icon:
            self.icon.icon = make_image(state)
            self.icon.title = f"Reel Notes bot: {self.status_text()}"
            self.icon.update_menu()

    def status_text(self) -> str:
        if self.state == "running" and self.started_at:
            mins = int((datetime.datetime.now() - self.started_at).total_seconds() // 60)
            return f"running ({mins // 60}h {mins % 60}m)"
        return self.state

    def watch(self) -> None:
        """Background loop: start after delay, restart after crashes, update icon."""
        time.sleep(STARTUP_DELAY)
        while True:
            with self.lock:
                died = self.should_run and not self.is_running() and self.proc is not None
                if died:
                    log(f"Bot stopped unexpectedly, restarting in {RESTART_DELAY}s")
                    self.proc = None
            if died:                            # icon and sleep outside the lock: the menu stays usable
                self.set_state("stopped")
                time.sleep(RESTART_DELAY)
            with self.lock:
                start = self.should_run and not self.is_running()
                if start:
                    self.start_bot()
            if start:
                self.set_state("starting")
                time.sleep(5)
            if self.is_running():
                self.set_state("running")
            elif not self.should_run:
                self.set_state("stopped")
            if self.icon:
                self.icon.title = f"Reel Notes bot: {self.status_text()}"
            time.sleep(5)

    # ---- menu actions --------------------------------------------------
    def open_notes(self, *_):
        if not NOTES.is_dir():          # e.g. Google Drive not started: don't create a fake folder
            return
        os.startfile(NOTES)

    def open_board(self, *_):
        webbrowser.open(BOARD_URL)      # the bot serves it; if the bot is stopped the page won't load

    def open_log(self, *_):
        LOG.touch()
        os.startfile(LOG)

    def restart(self, *_):
        with self.lock:
            self.stop_bot()
            self.should_run = True
            self.set_state("starting")
            self.start_bot()

    def toggle(self, *_):
        with self.lock:
            if self.should_run:
                self.should_run = False
                self.stop_bot()
                self.set_state("stopped")
            else:
                self.should_run = True
                self.set_state("starting")
                self.start_bot()

    def quit(self, icon, *_):
        with self.lock:
            self.should_run = False
            self.stop_bot()
        log("Tray app closed")
        icon.stop()

    def run(self) -> None:
        menu = pystray.Menu(
            pystray.MenuItem(lambda _: f"Status: {self.status_text()}", None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Open notes folder", self.open_notes, default=True),
            pystray.MenuItem("Open board", self.open_board),
            pystray.MenuItem("Open log", self.open_log),
            pystray.MenuItem("Restart bot", self.restart),
            pystray.MenuItem(lambda _: "Stop bot" if self.should_run else "Start bot", self.toggle),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", self.quit),
        )
        self.icon = pystray.Icon("reel-notes", make_image("starting"),
                                 "Reel Notes bot: starting", menu)
        threading.Thread(target=self.watch, daemon=True).start()
        self.icon.run()


def already_running() -> bool:
    """Stop a second copy (two bots at once = Telegram 'Conflict' error)."""
    global _lock
    _lock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        _lock.bind(("127.0.0.1", 47321))
        return False
    except OSError:
        return True


ALREADY_RUNNING = "Reel Notes is already running. Look for the R icon near the clock."


def main() -> int:
    if already_running():
        log("A second tray app was started and closed: one is already running")
        windll = getattr(ctypes, "windll", None)         # Windows only
        if windll:                # pythonw has no console, so a print would be lost
            windll.user32.MessageBoxW(None, ALREADY_RUNNING, "Reel Notes", 0x40)
        return 0
    log("Tray app started")
    BotRunner().run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
