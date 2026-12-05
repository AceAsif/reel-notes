"""Backfill older notes: header as title, Date, Category, Tags, Source, and an
[open] / [done] / [skipped] word on every to-do. Then rebuild INDEX.md and DONE.md.

Use (from the repo root):
  python tools/backfill_notes.py --limit 3     (dry run: shows the changes, writes nothing)
  python tools/backfill_notes.py --apply       (writes every changed note)
--apply refuses while the tray app is running (the bot could change a note at the same time).
"""
import argparse
import difflib
import socket
import sys
from pathlib import Path

from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
load_dotenv()  # before importing processor, so it sees NOTES_DIR
import processor  # noqa: E402

TRAY_LOCK = ("127.0.0.1", 47321)   # the port tray.already_running() holds while the tray runs


def tray_running() -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(TRAY_LOCK)
            return False
        except OSError:
            return True


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Backfill note headers and to-do status words.")
    ap.add_argument("--apply", action="store_true", help="write the changes (default: dry run)")
    ap.add_argument("--limit", type=int, help="dry run: show only this many notes")
    ap.add_argument("--force", action="store_true", help="apply even if the tray app is running")
    args = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    if args.apply and not args.force and tray_running():
        print("The tray app is running. Quit it from the tray first, then run this again.\n"
              "(If you only stopped the bot, add --force.)")
        return 1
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
