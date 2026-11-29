"""Backfill older notes: header as title, Date, Category, Tags, Source, and an
[open] / [done] / [skipped] word on every to-do. Then rebuild INDEX.md and DONE.md.

Use (from the repo root):
  python tools/backfill_notes.py --limit 3     (dry run: shows the changes, writes nothing)
  python tools/backfill_notes.py --apply       (writes every changed note)
"""
import argparse
import difflib
import sys
from pathlib import Path

from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
load_dotenv()  # before importing processor, so it sees NOTES_DIR
import processor  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Backfill note headers and to-do status words.")
    ap.add_argument("--apply", action="store_true", help="write the changes (default: dry run)")
    ap.add_argument("--limit", type=int, help="dry run: show only this many notes")
    args = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    changes = processor.backfill_notes(apply=args.apply, limit=None if args.apply else args.limit)
    if not args.apply:
        for path, old, new in changes:
            # only changed lines are shown, never the transcript around them
            diff = difflib.unified_diff(old.splitlines(), new.splitlines(), path.name, path.name,
                                        n=0, lineterm="")
            print("\n".join(diff), end="\n\n")
    print(f"{len(changes)} note(s) {'changed' if args.apply else 'would change'}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
