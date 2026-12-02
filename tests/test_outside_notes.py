"""Notes added to the notes folder outside the bot (e.g. by Muse) get the bot's format at start."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import processor as p  # noqa: E402


@pytest.fixture
def folder(tmp_path, monkeypatch):
    f = tmp_path / "drive"
    f.mkdir()
    monkeypatch.setattr(p, "NOTES_DIR", f)
    monkeypatch.setattr(p, "PENDING_DIR", tmp_path / "pending")
    monkeypatch.setattr(p, "LINK_INDEX_FILE", tmp_path / "link_index.json")
    monkeypatch.setattr(p, "enrich_with_github", lambda r, c, t: r)
    return f


def bot_note(title="Bot Tip"):
    data = {"title": title, "category": "tech", "summary": "A short summary.", "key_points": ["k"],
            "resources": [], "tags": ["python"], "claims": [], "quote": "", "lesson": "", "habit": "",
            "action_items": p.clean_actions(["Read the docs"])}
    return p.save_note(data, "words", "screen", "https://example.com/a",
                       saved_at=p.datetime(2026, 11, 1, 9, 0))


def test_bare_muse_note_gets_header_status_and_name(folder):
    (folder / "muse-plan.md").write_text(
        "Some intro text.\n## Action items\n- Buy milk\n* [X] Call Sam\n- [ ] Walk\n## Key points\n- k\n",
        encoding="utf-8")
    [new], _ = p.adopt_outside_notes()
    assert not (folder / "muse-plan.md").exists()
    assert p.NOTE_NAME_RE.match(new.name) and new.name.endswith("_muse-plan.md")
    lines = new.read_text(encoding="utf-8").split("\n")
    assert lines[0] == "# muse plan"
    assert [ln.split(":")[0] for ln in lines[2:5]] == ["- Date", "- Category", "- Source"]
    assert lines[4] == "- Source: -"
    text = "\n".join(lines)
    assert "- [ ] [open] Buy milk" in text and "- [x] [done] Call Sam" in text
    assert "- [ ] [open] Walk" in text and "- k\n" in text          # only to-do sections change
    assert "Some intro text.\n\n## Action items" in text           # blank line before headings
    assert [a["action"] for a in p.open_actions()] == ["Buy milk", "Walk"]


def test_muse_note_with_partial_header_keeps_its_values(folder):
    (folder / "2026-11-05_1000_trip.md").write_text(
        "# Trip\n\n- Date: 2026-11-05\n- Category: travel\n\n## Action items\n- [ ] Pack\n",
        encoding="utf-8")
    [new], _ = p.adopt_outside_notes()
    assert new.name == "2026-11-05_1000_trip.md"                   # already a bot-style name
    text = new.read_text(encoding="utf-8")
    assert "- Date: 2026-11-05\n- Category: travel\n- Source: -\n\n## Action items" in text
    assert "- [ ] [open] Pack" in text
    assert "2026-11-05 | Trip | travel | open 1, done 0" in (folder / "INDEX.md").read_text(encoding="utf-8")


def test_muse_note_shows_in_notes_search_and_index(folder):
    bot_note()
    (folder / "zebra.md").write_text("# Zebra facts\n\n## Summary\nStripes help.\n", encoding="utf-8")
    p.adopt_outside_notes()
    names = [f.name for f in p.note_paths(folder)]
    assert "zebra.md" not in names and any(n.endswith("_zebra-facts.md") for n in names)
    assert names[-1].endswith("_zebra-facts.md")                    # newest, so first in /notes
    assert [r["title"] for r in p.search_notes("stripes")] == ["Zebra facts"]
    assert "Zebra facts" in (folder / "INDEX.md").read_text(encoding="utf-8")


def test_bot_notes_are_left_alone(folder):
    path = bot_note()
    before = path.read_text(encoding="utf-8")
    assert p.adopt_outside_notes() == ([], {})
    assert path.read_text(encoding="utf-8") == before
    assert p.tidy_outside_note(before, path) == before


def test_adopt_is_a_no_op_twice_and_without_a_folder(folder, monkeypatch):
    (folder / "a.md").write_text("plain words\n", encoding="utf-8")
    assert len(p.adopt_outside_notes()[0]) == 1
    assert p.adopt_outside_notes() == ([], {})
    monkeypatch.setattr(p, "NOTES_DIR", folder / "missing")
    assert p.adopt_outside_notes() == ([], {})


# ---- a renamed note keeps its reminders (and the bot keeps its lists and jobs) -------------

MUSE = "# Plan\n\n- Date: 2026-11-05 10:00\n\n## Action items\n- [ ] Walk\n- [ ] Walk\n"


def test_rename_moves_reminders_and_cleanup_undo(folder):
    (folder / "muse-plan.md").write_text(MUSE, encoding="utf-8")
    old = p.open_actions()
    for a in old:
        p.add_reminder(a, p.datetime(2030, 1, 1, 9, 0))
    p.write_json_atomic(p.CLEANUP_UNDO_FILE, {"when": "x", "items": [{"path": "muse-plan.md", "line": "- [ ] Walk"}]})
    [new], moved = p.adopt_outside_notes()
    assert set(moved) == {a["id"] for a in old} and len(set(moved.values())) == 2   # "Walk" twice
    now_ids = [a["id"] for a in p.open_actions()]
    assert sorted(r["action_id"] for r in p.load_reminders()) == sorted(now_ids) == sorted(moved.values())
    assert all(p.find_action(r["action_id"]) for r in p.load_reminders())
    undo = p.json.loads(p.CLEANUP_UNDO_FILE.read_text(encoding="utf-8"))
    assert undo["items"][0]["path"] == new.name


def test_action_finished_knows_done_and_skipped(folder):
    (folder / "2026-11-05_1000_a.md").write_text(
        "# A\n\n- Date: 2026-11-05 10:00\n\n## Action items\n"
        "- [x] [done] 🔥 Ran ✅ 2026-11-06\n- [-] [skipped] Swam ❌ 2026-11-06\n- [ ] [open] Walk\n",
        encoding="utf-8")
    assert p.action_finished("Ran") and p.action_finished("Swam")
    assert not p.action_finished("Walk") and not p.action_finished("Fly")


import asyncio  # noqa: E402
import os  # noqa: E402
import types  # noqa: E402

os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test-token")
import bot  # noqa: E402


class Jobs:
    """Just enough of the job queue: named one-off jobs."""
    def __init__(self):
        self.jobs = []
    def run_once(self, callback, when, chat_id=None, data=None, name=None):
        self.jobs.append(types.SimpleNamespace(callback=callback, chat_id=chat_id, data=data, name=name,
                                               schedule_removal=lambda: None, removed=False))
    def get_jobs_by_name(self, name):
        return [j for j in self.jobs if j.name == name]


class Bot:
    def __init__(self):
        self.sent = []
    async def send_message(self, chat_id, text, reply_markup=None):
        self.sent.append(text)


def test_reminder_on_an_outside_note_still_fires_after_adopt(folder):
    (folder / "muse-plan.md").write_text(MUSE.replace("- [ ] Walk\n- [ ] Walk\n", "- [ ] Walk\n"),
                                         encoding="utf-8")
    [action] = p.open_actions()
    jobs, user_data = Jobs(), {7: {"todo_map": [action["id"]], "cleanup_ids": [action["id"]]}}
    bot.schedule_reminder(jobs, p.add_reminder(action, p.datetime(2030, 1, 1, 9, 0, tzinfo=bot.TIMEZONE)), 7)
    ctx = types.SimpleNamespace(application=types.SimpleNamespace(user_data=user_data, job_queue=jobs))
    asyncio.run(bot.adopt_outside_notes(ctx))
    [new_id] = [a["id"] for a in p.open_actions()]
    assert new_id != action["id"]
    assert user_data[7] == {"todo_map": [new_id], "cleanup_ids": [new_id]}
    [job] = jobs.get_jobs_by_name(f"remind:{new_id}")
    fired = Bot()
    asyncio.run(bot.send_reminder(types.SimpleNamespace(job=job, bot=fired)))
    assert fired.sent[0].startswith("⏰ Reminder!") and "Walk" in fired.sent[0]


def test_reminder_for_a_missing_to_do_says_so(folder):
    p.save_reminders([{"action_id": "abc", "text": "Call Sam", "when": "2030-01-01T09:00:00+00:00"}])
    fired = Bot()
    job = types.SimpleNamespace(data="abc", chat_id=7)
    asyncio.run(bot.send_reminder(types.SimpleNamespace(job=job, bot=fired)))
    assert "can't find" in fired.sent[0] and "Call Sam" in fired.sent[0]
    assert p.load_reminders() == []


def test_start_up_adopt_job_is_scheduled():
    names = [j.name for j in bot.build_app().job_queue.jobs()]
    assert "adopt_outside_notes" in names
