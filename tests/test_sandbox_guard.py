"""No test and no chat simulator run may write into the real notes folder."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import processor as p  # noqa: E402


def test_the_real_notes_folder_is_protected_in_every_test():
    assert p.PROTECTED_NOTES_DIR is not None
    assert Path(p.PROTECTED_NOTES_DIR).resolve() != Path(p.NOTES_DIR).resolve()


def test_guard_stops_a_write_into_the_protected_folder(tmp_path, monkeypatch):
    real = tmp_path / "real"
    real.mkdir()
    monkeypatch.setattr(p, "PROTECTED_NOTES_DIR", real)
    with pytest.raises(RuntimeError, match="real notes folder"):
        p.write_text_atomic(real / "2026-01-01_0900_x.md", "# X\n")
    monkeypatch.setattr(p, "NOTES_DIR", real)
    with pytest.raises(RuntimeError):
        p.write_note_file("2026-01-01_0900_x.md", "# X\n")
    assert list(real.iterdir()) == []                                      # nothing was written
    p.write_text_atomic(tmp_path / "ok.md", "# ok\n")                      # other folders are fine


def test_sample_notes_go_into_the_given_folder(tmp_path, monkeypatch):
    # the leak: write_sample_notes ignored its folder and wrote to processor.NOTES_DIR
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    import chat_sim
    other = tmp_path / "other"
    monkeypatch.setattr(p, "NOTES_DIR", other)
    monkeypatch.setattr(p, "enrich_with_github", lambda r, c, t: r)
    target = tmp_path / "sandbox"
    target.mkdir()
    chat_sim.write_sample_notes(target)
    assert len(p.note_paths(target)) == len(chat_sim.SAMPLE_NOTES) and not other.exists()


def test_sample_notes_are_refused_outside_the_sandbox(tmp_path, monkeypatch):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    import chat_sim
    monkeypatch.setattr(p, "PROTECTED_NOTES_DIR", None)
    with pytest.raises(SystemExit):
        chat_sim.write_sample_notes(tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_the_real_pending_folder_is_protected_too(tmp_path, monkeypatch):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    import chat_sim
    real_pending = tmp_path / "pending"
    monkeypatch.setattr(p, "PENDING_DIR", real_pending)
    with chat_sim.sandbox():
        with pytest.raises(RuntimeError):
            p.write_text_atomic(real_pending / "x.md", "x")
    assert not real_pending.exists()


def test_the_simulator_protects_the_real_folder_while_it_runs(tmp_path, monkeypatch):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    import chat_sim
    real = tmp_path / "real"
    monkeypatch.setattr(p, "NOTES_DIR", real)
    monkeypatch.setattr(p, "enrich_with_github", lambda r, c, t: r)
    with chat_sim.sandbox():
        assert Path(p.PROTECTED_NOTES_DIR) == real
        with pytest.raises(RuntimeError):
            p.write_text_atomic(real / "x.md", "x")
    assert not real.exists()


def test_every_private_file_is_in_the_temp_folder(tmp_path):
    # the search index once had no redirect here, so a test wrote the real one in the repo folder
    for name in dir(p):
        if name.endswith("_FILE") and name not in ("TOOL_CATALOG_FILE", "NAME_FIXES_FILE"):
            assert tmp_path in Path(getattr(p, name)).resolve().parents, name
