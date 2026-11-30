"""Print search scores to tune SEARCH_MIN_SCORE. Only numbers: no titles, no note text.

For each query: the top 10 notes by meaning score (raw cosine, 0-1) with their exact-word score.
Run it on your notes (reads them, writes nothing there):
  python tools/search_scores.py
  python tools/search_scores.py "my own query" "another query"
  python tools/search_scores.py --sample        (sample notes in a temp folder, for testing)
"""
import argparse
import contextlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import chat_sim  # noqa: E402  (loads the settings the way the bot does, and has the sandbox)
import processor  # noqa: E402

SHOULD_MATCH = ["claude code plugins", "stay motivated", "AI video tools"]
SHOULD_NOT = ["banana bread recipe", "car engine oil", "knitting patterns"]


def scores(query: str, top: int = 10) -> list[tuple[float, int]]:
    """(raw meaning score, exact-word score) for the best `top` notes by meaning."""
    results, meaning = processor._meaning_ranked(query)
    if not meaning:
        raise SystemExit("Ollama is off: start it and run this again.")
    rows = sorted(((r["meaning_raw"], r["word_raw"]) for r in results), reverse=True)
    return rows[:top]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Search scores (numbers only) to tune SEARCH_MIN_SCORE.")
    ap.add_argument("queries", nargs="*")
    ap.add_argument("--sample", action="store_true", help="use sample notes in a temp folder")
    args = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    groups = [("query", args.queries)] if args.queries else [("should match", SHOULD_MATCH),
                                                              ("should NOT match", SHOULD_NOT)]
    processor.PROTECTED_NOTES_DIR = processor.NOTES_DIR      # never write a note while reading scores
    with chat_sim.sandbox() if args.sample else contextlib.nullcontext():
        print(f"SEARCH_MIN_SCORE now: {processor.SEARCH_MIN_SCORE}")
        for label, queries in groups:
            for q in queries:
                rows = scores(q)
                print(f"\n[{label}] {q}")
                print("  meaning  exact")
                for meaning, word in rows:
                    print(f"  {meaning:.3f}    {word}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
