"""The actions board: its endpoints, and that each button changes the notes and state the
same way the Telegram commands do (so /todo and /week show the change)."""
import json
import os
import urllib.error
import urllib.request
from datetime import date, timedelta

import pytest

os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test-token")

import board  # noqa: E402
import bot  # noqa: E402
import processor  # noqa: E402

TODAY = date.today()


def note(days: int, *actions: str, name: str, tags: str = "", source: str = "-") -> None:
    folder = processor.NOTES_DIR
    folder.mkdir(exist_ok=True)
    day = TODAY - timedelta(days=days)
    body = "\n".join(f"- [ ] {a}" for a in actions)
    (folder / f"{day}_1200_{name}.md").write_text(
        f"# {name}\n\n- Type: tool\n- Source: {source}\n- Tags: {tags}\n\n## Action items\n{body}\n",
        encoding="utf-8")


@pytest.fixture
def server():
    srv = board.start(port=0)
    yield f"http://127.0.0.1:{srv.server_address[1]}", srv.server_address[1]
    srv.shutdown()
    srv.server_close()


def get(base, path="/api/board", host=None):
    req = urllib.request.Request(base + path, headers={"Host": host} if host else {})
    with urllib.request.urlopen(req) as r:
        return r.status, r.read()


def post(base, what, body, header=True, host=None):
    headers = {"Content-Type": "application/json", **({"X-Board": "1"} if header else {}),
               **({"Host": host} if host else {})}
    req = urllib.request.Request(f"{base}/api/{what}", json.dumps(body).encode(), headers, method="POST")
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read())


def board_json(base):
    return json.loads(get(base)[1])


def aid(text):
    return next(processor.action_id(a) for a in processor.open_actions() if a["action"] == text)


def test_columns_order_tags_links_and_page(server):
    base, _ = server
    note(5, "New one", name="new", tags="#ai")
    note(40, "Old one", "Old two", name="old", tags="#python #ai", source="https://example.com/reel/1")
    processor.toggle_pick(aid("New one"))
    data = board_json(base)
    assert [c["action"] for c in data["open"]] == ["Old one", "Old two"]       # oldest first, no picks
    assert [c["action"] for c in data["picks"]] == ["New one"] and data["picks_max"] == processor.PICKS_MAX
    old = data["open"][0]
    assert old["age"] == 40 and old["tags"] == ["python", "ai"] and old["title"] == "old"
    assert old["url"] == "https://example.com/reel/1" and data["picks"][0]["url"] == ""
    status, page = get(base, "/")
    assert status == 200 and b"<title>Actions board</title>" in page


def test_done_ticks_the_note_and_shows_in_todo_and_done(server):
    base, _ = server
    note(10, "Try the tool", "Read the docs", name="n", source="https://example.com/r")
    reply = post(base, "done", {"id": aid("Try the tool")})
    assert reply == {"ok": True, "message": "Done: Try the tool"}
    text = next(processor.NOTES_DIR.glob("*.md")).read_text(encoding="utf-8")
    assert "- [x] [done] Try the tool" in text and "- [ ] Read the docs" in text
    assert "Try the tool" not in bot.todo_page()[0]
    done = board_json(base)["done"]
    assert [d["action"] for d in done] == ["Try the tool"] and done[0]["url"] == "https://example.com/r"


def test_drop_skips_with_undo(server):
    base, _ = server
    note(10, "Junk action", name="n")
    assert post(base, "drop", {"id": aid("Junk action")})["ok"]
    assert "- [-] [skipped] Junk action" in next(processor.NOTES_DIR.glob("*.md")).read_text(encoding="utf-8")
    assert processor.open_actions() == []
    processor.undo_cleanup()                                   # /undocleanup puts it back
    assert [a["action"] for a in processor.open_actions()] == ["Junk action"]


def test_pick_full_changes_nothing_and_unpick(server):
    base, _ = server
    note(10, *[f"Task {i}" for i in range(processor.PICKS_MAX + 1)], name="n")
    for i in range(processor.PICKS_MAX):
        assert post(base, "pick", {"id": aid(f"Task {i}")})["ok"]
    before = processor.week_picks()
    reply = post(base, "pick", {"id": aid(f"Task {processor.PICKS_MAX}")})
    assert not reply["ok"] and reply["message"].startswith("Pick 3 is full")
    assert processor.week_picks() == before                    # nothing swapped
    assert f"({processor.PICKS_MAX}/{processor.PICKS_MAX} picked)" in bot.week_picker()[0]
    reply = post(base, "pick", {"id": aid("Task 0")})          # Pick on a picked card = unpick
    assert reply["ok"] and reply["message"].startswith("Removed from Pick 3")
    assert aid("Task 0") not in processor.week_picks()


def test_gone_action_and_bad_requests(server):
    base, _ = server
    note(10, "Only one", name="n")
    assert post(base, "done", {"id": "nope"}) == {"ok": False, "message": board.GONE}
    with pytest.raises(urllib.error.HTTPError) as e:
        post(base, "done", {"id": aid("Only one")}, header=False)          # another site's form post
    assert e.value.code == 403
    with pytest.raises(urllib.error.HTTPError) as e:
        get(base, host="evil.example:80")                                  # DNS rebinding
    assert e.value.code == 403
    with pytest.raises(urllib.error.HTTPError) as e:
        post(base, "rename", {"id": "x"})
    assert e.value.code == 404
    assert [a["action"] for a in processor.open_actions()] == ["Only one"]  # nothing changed


def test_localhost_host_name_is_allowed(server):
    base, port = server
    assert get(base, host=f"localhost:{port}")[0] == 200


def test_open_note_only_opens_real_notes(server, monkeypatch):
    base, _ = server
    note(10, "Something", name="n")
    opened = []
    monkeypatch.setattr(board.os, "startfile", opened.append, raising=False)
    name = next(processor.NOTES_DIR.glob("*.md")).name
    assert post(base, "open-note", {"file": name})["ok"] and opened[0].name == name
    assert not post(base, "open-note", {"file": "../.env"})["ok"] and len(opened) == 1


def test_notes_folder_missing_shows_the_message(server, monkeypatch, tmp_path):
    base, _ = server
    monkeypatch.setattr(processor, "NOTES_DIR", tmp_path / "gone")
    assert board_json(base) == {"error": processor.notes_missing_text()}


@pytest.mark.parametrize("err", board.DISCONNECTS)
def test_dropped_page_stops_quietly(server, monkeypatch, capsys, err):
    base, _ = server
    note(0, "Try it", name="Tool")
    sent = []

    def dead_socket(self, data, code=200):
        sent.append(data)
        raise err(10053, "the browser dropped the page")
    monkeypatch.setattr(board.Handler, "send_json", dead_socket)
    with pytest.raises(Exception):                            # server closes without a reply
        get(base)
    assert len(sent) == 1 and "error" not in sent[0]          # no "notes missing" retry
    assert "Traceback" not in capsys.readouterr().err


def test_real_error_still_shows_traceback(server, monkeypatch, capsys):
    base, _ = server
    monkeypatch.setattr(board, "board_data", lambda: 1 / 0)
    with pytest.raises(Exception):
        get(base)
    assert "ZeroDivisionError" in capsys.readouterr().err


def test_only_this_pc_and_busy_port_keeps_bot_running(server, capsys):
    base, port = server
    assert board.HOST == "127.0.0.1"
    assert board.start(port=port) is None                    # port taken: logged, no crash
    assert "Actions board not started" in capsys.readouterr().out


def test_tray_open_board(monkeypatch):
    import tray
    opened = []
    monkeypatch.setattr(tray.webbrowser, "open", opened.append)
    tray.BotRunner().open_board()
    assert opened == [tray.BOARD_URL] and tray.BOARD_URL.startswith("http://127.0.0.1:")


def test_drag_a_pick_to_another_slot_changes_the_order_everywhere(server):
    base, _ = server
    note(9, "One", "Two", "Three", name="a")
    for text in ("One", "Two", "Three"):
        processor.toggle_pick(aid(text))
    assert [c["action"] for c in board_json(base)["picks"]] == ["One", "Two", "Three"]
    assert post(base, "order", {"id": aid("Three"), "to": 0})["ok"]
    assert [c["action"] for c in board_json(base)["picks"]] == ["Three", "One", "Two"]
    assert [a["action"] for a in processor.open_actions()] == ["Three", "One", "Two"]   # /todo too
    assert not post(base, "order", {"id": "nope", "to": 0})["ok"]
    _, page = get(base, "/")
    assert b'post("order", {id: a.id, to: slot - 1}, up)' in page
