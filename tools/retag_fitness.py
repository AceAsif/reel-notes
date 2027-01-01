"""One-time retag: find old motivation notes that are really workouts (3 or more exercise moves
in the saved transcript, on-screen text or caption).

Use (from the repo root):
  python tools/retag_fitness.py            (dry run: lists the candidates, writes nothing)
  python tools/retag_fitness.py --apply    (makes each candidate again as a fitness note, like the
                                            ↪ Fitness button; only after the owner approved the list)
--apply refuses while the tray app is running (the bot could change a note at the same time).
"""
import argparse
import sys
from pathlib import Path

from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
load_dotenv()  # before importing processor, so it sees NOTES_DIR
import processor  # noqa: E402
from backfill_notes import tray_running  # noqa: E402


def candidates() -> list[Path]:
    found = []
    for path in processor.note_paths(processor.NOTES_DIR):
        if processor.note_sections(path).get("category") != "motivation":
            continue
        saved = processor.saved_inputs(path)
        if saved and processor.looks_like_workout("\n".join((saved["transcript"], saved["screen"],
                                                              saved["caption"]))):
            found.append(path)
    return found


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Find motivation notes that are really workouts.")
    ap.add_argument("--apply", action="store_true", help="retag them as fitness (default: dry run)")
    args = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    if args.apply and tray_running():
        print("The tray app is running. Stop the bot first.")
        return 1
    found = candidates()
    for path in found:
        lines = path.read_text(encoding="utf-8").splitlines()
        date = processor._header_value(lines, "Date")[:10] or path.name[:10]
        print(f"- {processor.note_sections(path)['title']} ({date})")
        if args.apply:
            processor.redo_from_saved(path, "fitness")
    print(f"{len(found)} candidate{'s' if len(found) != 1 else ''}"
          + (" retagged as fitness." if args.apply else " (dry run, nothing changed)."))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
