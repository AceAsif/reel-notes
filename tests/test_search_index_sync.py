"""The search index follows every note change, and embeds only what changed (fake embedder)."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import processor as p  # noqa: E402


@pytest.fixture
def embedded(tmp_path, monkeypatch):
    """The texts the fake embedder was asked to embed, in order."""
    folder = tmp_path / "drive"
    folder.mkdir()
    monkeypatch.setattr(p, "NOTES_DIR", folder)
    monkeypatch.setattr(p, "enrich_with_github", lambda r, c, t: r)
    calls = []

    def fake_embed(texts, prefix):
        calls.extend(texts)
        return [[float(len(t))] for t in texts]
    monkeypatch.setattr(p, "embed", fake_embed)
    return calls


def save(title, summary="A summary."):
    data = {"title": title, "category": "tech", "summary": summary, "key_points": ["k"], "resources": [],
            "tags": ["python"], "claims": [], "quote": "", "lesson": "", "habit": "",
            "action_items": p.clean_actions(["Read the docs", "Write a test"])}
    return p.save_note(data, "t", "s", f"https://example.com/{title}")


def index():
    return {name: e["title"] for name, e in
            json.loads(p.SEARCH_INDEX_FILE.read_text(encoding="utf-8"))["notes"].items()}


def test_save_adds_only_the_new_note(embedded):
    a = save("First Tip")
    assert index() == {a.name: "First Tip"} and len(embedded) == 1
    b = save("Second Tip")
    assert index() == {a.name: "First Tip", b.name: "Second Tip"} and len(embedded) == 2   # no full rebuild


def test_tick_skip_and_undo_keep_the_index_without_embedding(embedded):
    a = save("First Tip")
    before = len(embedded)
    p.complete_actions([1], "x")
    p.skip_with_undo([p.open_actions()[0]["id"]])
    p.undo_cleanup()
    assert index() == {a.name: "First Tip"} and len(embedded) == before          # searched text unchanged
    entry = json.loads(p.SEARCH_INDEX_FILE.read_text(encoding="utf-8"))["notes"][a.name]
    st = a.stat()
    assert entry["stamp"] == [st.st_mtime_ns, st.st_size]                         # up to date, not stale


def test_redo_replaces_the_entry(embedded):
    a = save("Old Title")
    new = save("New Title", summary="A new summary.")
    p.replace_note(a, a.read_text(encoding="utf-8"), new)
    assert index() == {a.name: "New Title"}


def test_delete_and_undelete(embedded):
    a, b = save("Keep Me"), save("Delete Me")
    p.delete_note(b)
    assert index() == {a.name: "Keep Me"}
    p.undelete_note()
    assert index() == {a.name: "Keep Me", b.name: "Delete Me"}


def test_ollama_off_never_stops_a_save(embedded, monkeypatch):
    def down(texts, prefix):
        raise ConnectionError("Ollama is off")
    monkeypatch.setattr(p, "embed", down)
    a = save("Offline Tip")
    assert a.is_file() and "Offline Tip" in (p.NOTES_DIR / "INDEX.md").read_text(encoding="utf-8")
    monkeypatch.setattr(p, "embed", lambda texts, prefix: [[1.0] for _ in texts])
    p.complete_actions([1], "x")                                                  # the next change catches up
    assert index() == {a.name: "Offline Tip"}
