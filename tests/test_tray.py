"""tray.py (log handle, log rotation, relative NOTES_DIR, second copy) and the backfill guard."""
import importlib
import socket
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
import tray  # noqa: E402


@pytest.fixture
def logs(tmp_path, monkeypatch):
    monkeypatch.setattr(tray, "LOG", tmp_path / "bot.log")
    monkeypatch.setattr(tray, "OLD_LOG", tmp_path / "bot.old.log")
    return tmp_path


def test_start_bot_closes_its_copy_of_the_log(logs, monkeypatch):
    seen = {}
    def popen(args, cwd, stdout, stderr, creationflags):
        seen["file"] = stdout
        return types.SimpleNamespace(poll=lambda: None)
    monkeypatch.setattr(tray.subprocess, "Popen", popen)
    tray.BotRunner().start_bot()
    assert seen["file"].closed                                     # no handle left open per restart


def test_big_log_is_rotated_at_start(logs, monkeypatch):
    monkeypatch.setattr(tray, "LOG_MAX_BYTES", 10)
    tray.LOG.write_text("x" * 20, encoding="utf-8")
    tray.rotate_log()
    assert tray.OLD_LOG.read_text(encoding="utf-8") == "x" * 20 and not tray.LOG.exists()
    tray.LOG.write_text("small", encoding="utf-8")
    tray.rotate_log()
    assert tray.LOG.read_text(encoding="utf-8") == "small"
    assert tray.OLD_LOG.name.endswith(".log")                      # *.log is in .gitignore


def test_missing_log_is_fine(logs):
    tray.rotate_log()


def test_relative_notes_dir_is_next_to_the_bot(monkeypatch):
    monkeypatch.setenv("NOTES_DIR", "my-notes")
    try:
        assert importlib.reload(tray).NOTES == tray.HERE / "my-notes"
    finally:
        monkeypatch.undo()
        importlib.reload(tray)


def test_second_copy_says_so(logs, monkeypatch):
    shown = []
    user32 = types.SimpleNamespace(MessageBoxW=lambda h, text, title, flags: shown.append(text))
    monkeypatch.setattr(tray.ctypes, "windll", types.SimpleNamespace(user32=user32), raising=False)
    monkeypatch.setattr(tray, "already_running", lambda: True)
    monkeypatch.setattr(tray.BotRunner, "run", lambda self: pytest.fail("must not start a second tray"))
    assert tray.main() == 0
    assert shown == [tray.ALREADY_RUNNING]
    assert "already running" in tray.LOG.read_text(encoding="utf-8")


# ---- tools/backfill_notes.py refuses --apply while the tray runs ---------------------------

import backfill_notes  # noqa: E402


def test_backfill_uses_the_tray_lock_port():
    assert f'bind({backfill_notes.TRAY_LOCK!r})'.replace("'", '"') in (ROOT / "tray.py").read_text(encoding="utf-8")


def test_backfill_apply_refuses_while_tray_runs(monkeypatch, capsys):
    monkeypatch.setattr(backfill_notes, "tray_running", lambda: True)
    monkeypatch.setattr(backfill_notes.processor, "backfill_notes", lambda **k: pytest.fail("must not write"))
    assert backfill_notes.main(["--apply"]) == 1
    assert "tray app is running" in capsys.readouterr().out


def test_backfill_dry_run_and_force_still_work(monkeypatch):
    monkeypatch.setattr(backfill_notes, "tray_running", lambda: True)
    calls = []
    monkeypatch.setattr(backfill_notes.processor, "backfill_notes", lambda **k: calls.append(k) or [])
    assert backfill_notes.main([]) == 0 and backfill_notes.main(["--apply", "--force"]) == 0
    assert [c["apply"] for c in calls] == [False, True]


def test_tray_running_sees_a_held_port(monkeypatch):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        monkeypatch.setattr(backfill_notes, "TRAY_LOCK", s.getsockname())
        assert backfill_notes.tray_running()


def test_watch_does_not_start_a_bot_while_the_menu_holds_the_lock(monkeypatch):
    import threading
    runner = tray.BotRunner()
    starts = []
    monkeypatch.setattr(runner, "start_bot", lambda: starts.append(1))
    monkeypatch.setattr(runner, "set_state", lambda state: None)
    class Stop(Exception):
        pass
    def fake_sleep(seconds):
        if starts:
            raise Stop                                            # one start seen: end the loop
    monkeypatch.setattr(tray.time, "sleep", fake_sleep)
    def run():
        try:
            runner.watch()
        except Stop:
            pass
    with runner.lock:                                             # "Restart bot" is busy
        thread = threading.Thread(target=run)
        thread.start()
        thread.join(0.3)
        assert starts == []
    thread.join(2)
    assert starts == [1] and not thread.is_alive()
