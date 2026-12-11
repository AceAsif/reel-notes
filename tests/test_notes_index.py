"""INDEX.md, DONE.md, WEEKLY.md, the note header, [open]/[done]/[skipped] and the backfill."""
import sys
from datetime import date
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
    monkeypatch.setattr(p, "CLEANUP_UNDO_FILE", tmp_path / "cleanup_undo.json")
    monkeypatch.setattr(p, "LINK_INDEX_FILE", tmp_path / "link_index.json")
    monkeypatch.setattr(p, "enrich_with_github", lambda r, c, t: r)
    return f


def sample(title="Sample Tip", actions=("Read the docs",), source="https://example.com/a", when=None):
    data = {"title": title, "category": "tech", "summary": "A short summary.", "key_points": ["k"],
            "resources": [], "tags": ["python"], "claims": [], "quote": "", "lesson": "", "habit": "",
            "action_items": p.clean_actions(list(actions))}
    return p.save_note(data, "SECRET TRANSCRIPT WORDS", "screen words", source, saved_at=when)


def read(f, name):
    return (f / name).read_text(encoding="utf-8")


def test_new_note_starts_with_the_header_block(folder):
    lines = sample().read_text(encoding="utf-8").splitlines()
    assert lines[0] == "# Sample Tip"
    assert [ln.split(":")[0] for ln in lines[2:6]] == ["- Date", "- Type", "- Tags", "- Source"]
    assert lines[5] == "- Source: https://example.com/a"


def test_status_words_follow_tick_skip_and_undo(folder):
    path = sample(actions=["Read the docs", "Write a test"])
    assert path.read_text(encoding="utf-8").count("- [ ] [open] ") == 2
    p.complete_actions([1], "x")
    text = path.read_text(encoding="utf-8")
    assert "- [x] [done] " in text and "- [ ] [open] " in text
    assert len(p.skip_with_undo([a["id"] for a in p.open_actions()])) == 1
    assert "- [-] [skipped] " in path.read_text(encoding="utf-8")
    assert p.undo_cleanup() == 1
    text = path.read_text(encoding="utf-8")
    assert "- [ ] [open] " in text and "[skipped]" not in text
    assert [a["action"] for a in p.open_actions()] == ["Write a test"]     # parsers ignore the word


def test_index_and_done_are_rebuilt_and_have_no_transcript(folder):
    sample("Older Tip", when=p.datetime(2026, 11, 1, 9, 0))
    sample("Newer Tip", when=p.datetime(2026, 11, 2, 9, 0))
    index = read(folder, "INDEX.md")
    assert index.index("Newer Tip") < index.index("Older Tip")             # newest first
    assert "- 2026-11-02 | Newer Tip | tech | open 1, done 0" in index
    p.complete_actions([1], "x")
    p.add_learning(p.done_actions()[0]["file"], "Read the docs", "it has a quick start")
    today = f"{date.today():%Y-%m-%d}"
    assert f"- {today} | Read the docs | Older Tip | Learned: it has a quick start" in read(folder, "DONE.md")
    assert "open 0, done 1" in read(folder, "INDEX.md")
    for name in ("INDEX.md", "DONE.md"):
        assert "SECRET TRANSCRIPT" not in read(folder, name)


def test_folder_files_are_never_notes(folder):
    sample()
    (folder / "WEEKLY.md").write_text("# Weekly review\n\n## Action items\n- [ ] [open] Fake\n", encoding="utf-8")
    assert len(p.note_paths(folder)) == 1 and (folder / "INDEX.md").is_file()
    assert all(x.name not in p.FOLDER_FILES for _, x in p._note_files())
    assert [a["action"] for a in p.open_actions()] == ["Read the docs"]
    assert p.search_notes("Weekly review") == [] and p.search_notes("Notes index") == []
    assert p.duplicate_notes() == []


def test_files_go_to_the_pending_folder_when_the_notes_folder_is_missing(folder, monkeypatch):
    monkeypatch.setattr(p, "NOTES_DIR", folder / "gone")
    p.rebuild_folder_files()
    assert (p.PENDING_DIR / "INDEX.md").is_file() and (p.PENDING_DIR / "DONE.md").is_file()


OLD_NOTE = """# Old Tip

- Date: 2026-10-01 08:00
- Category: tech
- Source: https://example.com/old
- Language: en
- Tags: #python

## Summary
s

## Action items
- [ ] 🔥 Do it
- [x] Done it ✅ 2026-10-02

## Transcript
- [ ] not an action
"""


def test_backfill_dry_run_then_apply(folder):
    path = folder / "2026-10-01_0800_old-tip.md"
    path.write_text(OLD_NOTE, encoding="utf-8")
    changes = p.backfill_notes()
    assert [c[0] for c in changes] == [path] and path.read_text(encoding="utf-8") == OLD_NOTE   # dry run
    new = changes[0][2].splitlines()
    assert new[:7] == ["# Old Tip", "", "- Date: 2026-10-01 08:00", "- Category: tech", "- Tags: #python",
                       "- Source: https://example.com/old", "- Language: en"]
    assert "- [ ] [open] 🔥 Do it" in new and "- [x] [done] Done it ✅ 2026-10-02" in new
    assert "- [ ] not an action" in new                                    # transcript untouched
    p.backfill_notes(apply=True)
    assert p.backfill_notes() == []                                        # running it again changes nothing
    assert "open 1, done 1" in read(folder, "INDEX.md")
    assert p.open_actions()[0]["action"] == "Do it"


def test_backfill_adds_missing_header_lines(folder):
    path = folder / "2026-09-05_1200_bare.md"
    path.write_text("# Bare\n\n## Summary\ns\n", encoding="utf-8")
    new = p.backfill_text(path, path.read_text(encoding="utf-8")).splitlines()
    assert new[:7] == ["# Bare", "", "- Date: 2026-09-05 12:00", "- Category: other", "- Tags: ",
                       "- Source: -", ""]


def test_backfill_keeps_one_blank_line_under_the_title(folder):
    path = folder / "2026-10-05_1200_habit.md"
    path.write_text("# Habit\n\n- Date: 2026-10-05 12:00\n- Category: motivation\n- Source: screenshot\n\n"
                    "## Summary\ns\n", encoding="utf-8")
    assert p.backfill_text(path, path.read_text(encoding="utf-8")).startswith(
        "# Habit\n\n- Date: 2026-10-05 12:00\n- Category: motivation\n- Tags: \n- Source: screenshot\n\n## Summary\n")


def test_backfilled_note_keeps_the_same_open_count(folder):
    # regression: the open count must not change after the backfill (double space, habits, done lines)
    path = folder / "2026-10-03_0900_mixed.md"
    path.write_text("# Mixed\n\n- Category: tech\n- Source: x\n\n## Action items\n- [ ] 🔥 One\n- [ ]  Two\n"
                    "- [x] Done ✅ 2026-10-04\n  - 💡 Learned: a\n- [-] Skip ❌ 2026-10-04\n\n"
                    "## Habit to try\n- [ ] 🧠 Every day, walk\n\n## Transcript\n- [ ] not an action\n",
                    encoding="utf-8")
    before = [(a["action"], a["id"]) for a in p.open_actions()]
    p.backfill_notes(apply=True)
    assert [(a["action"], a["id"]) for a in p.open_actions()] == before and len(before) == 3


def test_hide_status_in_what_the_bot_shows(folder):
    path = sample(actions=["Read the docs"])
    p.complete_actions([1], "x")
    shown = p.note_summary_text(path) + p.short_note(path.read_text(encoding="utf-8"))
    assert "[done]" not in shown and "[open]" not in shown and "- [x] " in shown
    assert "[done]" in path.read_text(encoding="utf-8")                    # the file keeps it


def test_delete_moves_to_deleted_and_undelete_puts_it_back(folder, tmp_path, monkeypatch):
    monkeypatch.setattr(p, "STATE_FILE", tmp_path / "state_for_test.json")
    monkeypatch.setattr(p, "SEARCH_INDEX_FILE", tmp_path / "index_for_test.json")
    monkeypatch.setattr(p, "embed", lambda texts, prefix: [[1.0] for _ in texts])
    keep, gone = sample("Keep Me"), sample("Delete Me", source="https://example.com/b")
    p.sync_search_index()
    moved = p.delete_note(gone)
    assert not gone.exists() and moved.parent == folder / "deleted" and moved.is_file()
    assert p.note_paths(folder) == [keep] and "Delete Me" not in read(folder, "INDEX.md")
    assert list(p.sync_search_index()["notes"]) == [keep.name]
    assert p.search_notes("Delete") == [] and p.open_actions()[0]["title"] == "Keep Me"
    assert p.undelete_note() == gone and gone.is_file() and "Delete Me" in read(folder, "INDEX.md")
    assert p.undelete_note() is None


def test_plain_screenshot_is_not_saved(folder, monkeypatch, tmp_path):
    shot = tmp_path / "a.png"
    shot.write_bytes(b"x")
    monkeypatch.setattr(p, "image_text", lambda s, w: "12:30 battery 80%")
    monkeypatch.setattr(p, "summarise", lambda t, s, c: {
        "title": "Phone", "category": "other", "summary": "s", "key_points": [], "resources": [],
        "tags": [], "claims": [], "action_items": [], "quote": "", "lesson": "", "habit": ""})
    monkeypatch.setattr(p, "ask_ollama_json", lambda prompt, schema=None: {"learnable": False})
    path, data = p.process_videos([shot], "screenshot", check_screenshots=True)
    assert path is None and p.note_paths(folder) == []
    assert p.save_note(data, *data.pop("held")).is_file()                  # Save
    monkeypatch.setattr(p, "ask_ollama_json", lambda prompt, schema=None: {"learnable": True})
    assert p.process_videos([shot], "screenshot", check_screenshots=True)[0] is not None
    monkeypatch.setattr(p, "ask_ollama_json", lambda prompt, schema=None: {"learnable": False})
    assert p.process_videos([shot], "screenshot")[0] is not None           # reels/videos: no check


def test_already_backfilled_double_space_line_keeps_its_text_and_id(folder):
    # a line the first backfill wrote as '[open]  Two' (two spaces) must read as 'Two'
    path = folder / "2026-10-03_0900_two.md"
    path.write_text("# Two\n\n## Action items\n- [ ]  Two\n", encoding="utf-8")
    before = [(a["action"], a["id"]) for a in p.open_actions()]
    path.write_text("# Two\n\n## Action items\n- [ ] [open]  Two\n", encoding="utf-8")
    assert [(a["action"], a["id"]) for a in p.open_actions()] == before == [("Two", before[0][1])]


def test_backfill_keeps_a_tick_made_while_it_runs(folder, monkeypatch):
    path = folder / "2026-10-01_0800_old-tip.md"
    path.write_text(OLD_NOTE, encoding="utf-8")
    real = p.backfill_text

    def tick_after_the_scan(note, text):
        out = real(note, text)
        if text == OLD_NOTE:                      # the bot ticks "Do it" between the scan and the write
            note.write_text(OLD_NOTE.replace("- [ ] 🔥 Do it", "- [x] 🔥 Do it ✅ 2026-10-05"), encoding="utf-8")
        return out
    monkeypatch.setattr(p, "backfill_text", tick_after_the_scan)
    p.backfill_notes(apply=True)
    text = path.read_text(encoding="utf-8")
    assert "- [x] [done] 🔥 Do it ✅ 2026-10-05" in text and "[open] 🔥 Do it" not in text


def test_failed_swap_leaves_no_temp_file(folder, monkeypatch):
    path = folder / "note.md"
    path.write_text("# Old\n", encoding="utf-8")

    def busy(src, dst):
        raise PermissionError("the sync app holds the file")
    monkeypatch.setattr(p.os, "replace", busy)
    monkeypatch.setattr(p.time, "sleep", lambda s: None)
    with pytest.raises(PermissionError):
        p.write_text_atomic(path, "# New\n")
    assert [f.name for f in folder.iterdir()] == ["note.md"]
    assert path.read_text(encoding="utf-8") == "# Old\n"


def test_backfill_skips_a_note_deleted_while_it_runs(folder, monkeypatch):
    gone, kept = folder / "2026-10-01_0800_old-tip.md", folder / "2026-10-02_0800_other.md"
    gone.write_text(OLD_NOTE, encoding="utf-8")
    kept.write_text(OLD_NOTE.replace("# Old Tip", "# Other"), encoding="utf-8")
    real = p.backfill_text

    def delete_after_the_scan(note, text):
        out = real(note, text)
        if note == kept:                          # the scan is done: /delete the first note now
            gone.unlink(missing_ok=True)
        return out
    monkeypatch.setattr(p, "backfill_text", delete_after_the_scan)
    p.backfill_notes(apply=True)
    assert not gone.exists() and "[open] 🔥 Do it" in kept.read_text(encoding="utf-8")
