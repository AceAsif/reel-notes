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
    assert [ln.split(":")[0] for ln in lines[2:6]] == ["- Date", "- Category", "- Tags", "- Source"]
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
