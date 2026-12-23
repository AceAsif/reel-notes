"""YouTube links for videos a reel mentions: a fake AI step and a fake yt-dlp search, no network."""
from datetime import datetime

import processor as p

HIT = {"id": "abc123def45", "title": "How I Learn Anything Fast", "channel": "Ali Abdaal", "duration": 754}
LINK = "https://www.youtube.com/watch?v=abc123def45"
SAID = "Go watch the YouTube video How I Learn Anything Fast by Ali Abdaal."


def fake_search(results, sent=None):
    def search(query):
        if sent is not None:
            sent.append(query)
        return [dict(r) for r in results]
    return search


def fake_ai(videos, note=None, prompts=None):
    """The video step gets `videos`; the note prompt gets `note`."""
    def ask(prompt, schema=None, **k):
        if prompts is not None:
            prompts.append(prompt)
        if prompt.startswith("List the YouTube videos"):
            return {"videos": videos}
        return dict(note or {})
    return ask


def video(name="How I Learn Anything Fast", **extra):
    return {"name": name, "link": "", **extra}


def ali(title="How I Learn Anything Fast", creator="Ali Abdaal"):
    return {"title": title, "creator": creator}


def test_good_match_gets_link_channel_and_length(monkeypatch):
    sent = []
    monkeypatch.setattr(p, "youtube_search", fake_search([HIT], sent))
    res = [video()]
    assert p.find_youtube_links(res, [ali()]) == (1, 1)
    assert res[0]["link"] == LINK
    assert sent == ["Ali Abdaal How I Learn Anything Fast"]     # only title and creator are sent
    assert p.resource_line(res[0]) == f"How I Learn Anything Fast {LINK} · Ali Abdaal · 12:34"


def test_each_line_is_searched_once_even_when_the_note_is_read_again(monkeypatch):
    sent = []
    monkeypatch.setattr(p, "youtube_search", fake_search([], sent))
    for _ in range(15):                          # a redo, /relink, a note changed while we looked...
        p.find_youtube_links([video()], [ali()])
    assert sent == ["Ali Abdaal How I Learn Anything Fast"]
    clock = [p.time.monotonic() + p.YOUTUBE_CACHE_SECONDS + 1]
    monkeypatch.setattr(p.time, "monotonic", lambda: clock[0])
    p.find_youtube_links([video()], [ali()])
    assert len(sent) == 2                        # an hour later it may search again


def test_a_failed_search_is_not_remembered(monkeypatch):
    calls = []
    def flaky(query):
        calls.append(query)
        if len(calls) == 1:
            raise TimeoutError("read timed out")
        return [dict(HIT)]
    monkeypatch.setattr(p, "youtube_search", flaky)
    res = [video()]
    p.find_youtube_links(res, [ali()])
    p.find_youtube_links(res, [ali()])
    assert len(calls) == 2 and res[0]["link"] == LINK


def test_title_with_channel_and_brackets_still_matches(monkeypatch):
    dressed = {**HIT, "title": "Ali Abdaal - How I Learn Anything Fast (Full Video) | Study Tips"}
    monkeypatch.setattr(p, "youtube_search", fake_search([dressed]))
    res = [video()]
    p.find_youtube_links(res, [ali()])
    assert res[0]["link"] == LINK


def test_weak_title_or_other_channel_is_rejected(monkeypatch):
    monkeypatch.setattr(p, "youtube_search", fake_search([{**HIT, "title": "Learn Anything in 20 Hours"}]))
    res = [video()]
    assert p.find_youtube_links(res, [ali(creator="")]) == (1, 0)
    assert "No link found" in p.resource_line(res[0])
    monkeypatch.setattr(p, "youtube_search", fake_search([{**HIT, "channel": "Copy Cat Clips"}]))
    p.find_youtube_links(res, [ali()])
    assert res[0]["link"] == ""


def test_no_results_keeps_no_link(monkeypatch):
    monkeypatch.setattr(p, "youtube_search", fake_search([]))
    res = [video()]
    p.find_youtube_links(res, [ali()])
    assert res[0]["link"] == ""


def test_timeout_is_skipped(monkeypatch):
    def slow(query):
        raise TimeoutError("read timed out")
    monkeypatch.setattr(p, "youtube_search", slow)
    res = [video()]
    assert p.find_youtube_links(res, [ali()]) == (1, 0)
    assert res[0]["link"] == ""


def test_a_video_with_no_resource_line_is_not_searched(monkeypatch):
    sent = []
    monkeypatch.setattr(p, "youtube_search", fake_search([HIT], sent))
    res = [{"name": "Claude Code", "link": ""}]
    assert p.find_youtube_links(res, [ali()]) == (0, 0) and sent == []
    assert p.find_youtube_links(res, [{"title": "Claude Code in 10 minutes"}]) == (0, 0)   # a tool line
    assert sent == [] and res[0]["link"] == ""


NAVAL = {"id": "naval000001", "title": "How to Get Rich: Every Episode", "channel": "Naval", "duration": 12937}


# The five cards the reel "Life Changing YouTube Videos" shows: title, channel, length on screen
CARDS = [("How to Get Rich", "Naval", "3:35:37"),
         ("Happiness", "Steve Cutts", "4:17"),
         ("Learning how to learn | Barbara Oakley | TEDxOaklandUniversity", "TEDx Talks", "17:51"),
         ("Give Me 10 Minutes to Help You Become Dangerously Confident", "TEDx Talks", "11:20"),
         ("The Power of Delusional Self Belief", "Modern Ideas", "11:52")]


def test_same_channel_takes_only_the_same_name_or_the_channel_inside_the_creator():
    assert p._same_channel("Naval Ravikant", "Naval")
    assert p._same_channel("Rick Astley", "RickAstleyVEVO") and p._channel_key("RickAstleyVEVO") == "rickastley"
    assert p._same_channel("TEDx Talks", "TEDx Talks")
    assert not p._same_channel("Steve Cutts", "Steve Cutts Fans")
    assert not p._same_channel("Mark", "Mark Rober")


def test_fan_channel_is_rejected(monkeypatch):
    monkeypatch.setattr(p, "youtube_search", fake_search(
        [{"id": "reupload001", "title": "Happiness", "channel": "Steve Cutts Fans", "duration": 250}]))
    assert p.youtube_match("Happiness", "Steve Cutts") is None


def test_each_card_finds_its_video_and_skips_the_decoy(monkeypatch):
    for n, (title, channel, shown) in enumerate(CARDS):
        real = {"id": f"real0000{n:03}", "title": title, "channel": channel, "duration": p.parse_length(shown)}
        decoy = {"id": f"fake0000{n:03}", "title": title, "channel": "Clips Daily", "duration": 159}
        monkeypatch.setattr(p, "youtube_search", fake_search([decoy, real]))
        hit = p.youtube_match(title, "", channel, p.parse_length(shown))
        assert hit and hit["link"].endswith(f"real0000{n:03}"), title


def test_card_3_rejects_the_short_clip_and_takes_the_tedx_talk(monkeypatch, capsys):
    title = CARDS[2][0]
    clip = {"id": "clip0000239", "title": title, "channel": "Barbara Oakley", "duration": 159}
    talk = {"id": "talk0001751", "title": title, "channel": "TEDx Talks", "duration": 1071}
    monkeypatch.setattr(p, "youtube_search", fake_search([clip]))
    assert p.youtube_match(title, "Barbara Oakley", "TEDx Talks", 1071) is None   # speaker channel is no proof
    assert "length 2:39 is not 17:51" in capsys.readouterr().out
    p._youtube_cache.clear()                     # the same search again would come from memory
    monkeypatch.setattr(p, "youtube_search", fake_search([clip, talk]))
    hit = p.youtube_match(title, "Barbara Oakley", "TEDx Talks", 1071)
    assert hit["link"].endswith("talk0001751") and hit["channel"] == "TEDx Talks"


def test_shorter_title_with_the_same_length_is_accepted(monkeypatch):
    sent = []
    monkeypatch.setattr(p, "youtube_search", fake_search([NAVAL], sent))
    hit = p.youtube_match("How to Get Rich", "Naval Ravikant", "Naval", p.parse_length("3:35:37"))
    assert hit["link"].endswith("naval000001") and hit["duration"] == 12937
    assert sent == ["Naval Ravikant How to Get Rich"]           # creator + title, nothing else


def test_short_title_by_creator_alone_is_not_enough(monkeypatch):
    monkeypatch.setattr(p, "youtube_search", fake_search([NAVAL]))
    assert p.youtube_match("How to Get Rich", "Naval Ravikant") is None


def test_same_title_with_wrong_length_and_channel_is_rejected(monkeypatch, capsys):
    wrong = {**NAVAL, "title": "How to Get Rich", "channel": "Picking Nuggets", "duration": 646}
    monkeypatch.setattr(p, "youtube_search", fake_search([wrong]))
    assert p.youtube_match("How to Get Rich", "Naval Ravikant", "Naval", 12937) is None
    out = capsys.readouterr().out                               # one line: what we looked for, best, why
    assert ('youtube: not found: "How to Get Rich" by "Naval Ravikant", on screen "Naval" 3:35:37; '
            'best "How to Get Rich" (Picking Nuggets, 10:46), score 1.00: length 10:46 is not 3:35:37') in out
    assert out.count("\n") == 1


def test_same_length_on_another_channel_than_the_screen_is_rejected(monkeypatch):
    reupload = {"id": "reupload001", "title": "The Power of Delusional Self-Belief",
                "channel": "Motivation Hub", "duration": 710}
    monkeypatch.setattr(p, "youtube_search", fake_search([reupload]))
    assert p.youtube_match(CARDS[4][0], "", "Modern Ideas", 712) is None


def test_length_is_read_from_the_video_when_the_search_has_none(monkeypatch):
    monkeypatch.setattr(p, "youtube_search", fake_search([{**NAVAL, "duration": None}]))
    monkeypatch.setattr(p, "youtube_duration", lambda video_id: 12937)
    assert p.youtube_match("How to Get Rich", "", "Naval", 12937)["link"].endswith("naval000001")


def test_several_passing_results_prefer_the_same_length(monkeypatch):
    monkeypatch.setattr(p, "youtube_search", fake_search([
        {"id": "nolength001", "title": "Happiness", "channel": "Steve Cutts"},
        {"id": "original001", "title": "Happiness", "channel": "", "uploader_id": "@steve_cutts", "duration": 257}]))
    assert p.youtube_match("Happiness", "Steve Cutts", "Steve Cutts", 257)["link"].endswith("original001")


def test_no_creator_and_a_loose_match_is_rejected(monkeypatch, capsys):
    monkeypatch.setattr(p, "youtube_search", fake_search([NAVAL]))
    assert p.youtube_match("How to Get Rich", "") is None
    assert "not found" in capsys.readouterr().out


def test_ai_step_passes_on_screen_channel_and_length(monkeypatch):
    title = CARDS[2][0]
    card = {"title": title, "creator": "Barbara Oakley", "channel": "TEDx Talks", "duration": "17:51"}
    monkeypatch.setattr(p, "ask_ollama_json", fake_ai([card]))
    monkeypatch.setattr(p, "youtube_search", fake_search([
        {"id": "clip0000239", "title": title, "channel": "Barbara Oakley", "duration": 159},
        {"id": "talk0001751", "title": title, "channel": "TEDx Talks", "duration": 1071}]))
    res = p.link_youtube_videos([video(title)], f"Watch this video. {title} TEDx Talks 17:51")
    assert res[0]["link"].endswith("talk0001751")


def test_parse_length():
    assert [p.parse_length(s) for s in ("17:51", "3:35:37", "4:17", "754", "", None, "soon")] == \
        [1071, 12937, 257, 754, 0, 0, 0]


def test_at_most_six_searches_per_note(monkeypatch):
    sent = []
    monkeypatch.setattr(p, "youtube_search", fake_search([], sent))
    names = [f"Great Talk Number {n}" for n in range(8)]
    p.find_youtube_links([video(n) for n in names], [{"title": n, "creator": ""} for n in names])
    assert len(sent) == p.YOUTUBE_MAX_SEARCHES == 6


def test_name_fixes_run_before_the_search(monkeypatch):
    sent = []
    monkeypatch.setattr(p, "youtube_search", fake_search([], sent))
    p.find_youtube_links([video("Claude Code in 10 minutes")], [{"title": "cloud code in 10 minutes"}])
    assert sent == ["Claude Code in 10 minutes"]


def test_ai_step_finds_videos_with_no_watch_todo_and_logs(monkeypatch, capsys):
    prompts = []
    monkeypatch.setattr(p, "ask_ollama_json", fake_ai([ali()], prompts=prompts))
    monkeypatch.setattr(p, "youtube_search", fake_search([HIT]))
    res = p.link_youtube_videos([video(), {"name": "Some Tool", "link": ""}], SAID)
    assert res[0]["link"] == LINK and res[1]["link"] == ""
    assert "youtube: extracted 1, searched 1, linked 1" in capsys.readouterr().out
    assert SAID in prompts[0]                                    # the text only goes to the local AI


def test_no_video_words_skip_the_ai_step(monkeypatch, capsys):
    monkeypatch.setattr(p, "ask_ollama_json", lambda *a, **k: (_ for _ in ()).throw(AssertionError))
    p.link_youtube_videos([video()], "Install this tool and try it today.")
    assert "youtube: skipped: the text names no video" in capsys.readouterr().out


def test_empty_list_from_the_ai_links_nothing(monkeypatch, capsys):
    sent = []
    monkeypatch.setattr(p, "ask_ollama_json", fake_ai([]))
    monkeypatch.setattr(p, "youtube_search", fake_search([HIT], sent))
    res = p.link_youtube_videos([video()], SAID)
    assert res[0]["link"] == "" and sent == []
    assert "youtube: extracted 0, searched 0, linked 0" in capsys.readouterr().out


def test_ai_step_failing_is_skipped(monkeypatch, capsys):
    p.link_youtube_videos([video()], SAID)                     # conftest: requests.post fails
    assert "youtube: skipped: the AI step failed" in capsys.readouterr().out


def test_new_note_links_the_video_without_a_watch_todo(monkeypatch, tmp_path):
    monkeypatch.setattr(p, "NOTES_DIR", tmp_path / "drive")
    monkeypatch.setattr(p, "enrich_with_github", lambda r, c, t: r)
    monkeypatch.setattr(p, "all_tags", lambda: [])
    monkeypatch.setattr(p, "youtube_search", fake_search([HIT]))
    note = {"title": "Learn faster", "category": "motivation", "tags": ["learning"], "summary": "S.",
            "key_points": ["P"],
            "claims": [{"claim": "The video is free on YouTube", "why": "Check it"},
                       {"claim": "10x faster learning", "why": "No source"}],
            "resources": [{"name": "How I Learn Anything Fast", "link": ""}],
            "action_items": [{"text": "Try one study trick tonight", "priority": "normal", "type": "habit"}]}
    monkeypatch.setattr(p, "ask_ollama_json", fake_ai([ali()], note))
    data = p.summarise(SAID, "", "")
    text = p.save_note(data, SAID, "", "https://example.com/r",
                       saved_at=datetime(2026, 12, 8, 10, 0)).read_text(encoding="utf-8")
    assert f"- How I Learn Anything Fast {LINK} · Ali Abdaal · 12:34" in text
    assert "Watch" not in "\n".join(ln for ln in text.splitlines() if ln.startswith("- [ ]"))
    assert [c["claim"] for c in data["claims"]] == ["10x faster learning"]


def test_free_or_public_video_claims_are_dropped():
    claims = [{"claim": "This YouTube video is free to watch", "why": "x"},
              "The talk is publicly available", "The full talk is on YouTube for free",
              {"claim": "Free API for everyone", "why": "y"},
              "Free Claude Code course in this video", "This video shows a free tool that beats GPT"]
    assert [c["claim"] for c in p.clean_claims(claims)] == [
        "Free API for everyone", "Free Claude Code course in this video",
        "This video shows a free tool that beats GPT"]
    assert "free, public or available" in p.PROMPT


NOTE = """# Learn faster

## Resources
- How I Learn Anything Fast — No link found
- Some Tool — No link found

## Action items
- [ ] Try one study trick tonight 📅 2026-12-20

## Transcript
Go watch the YouTube video How I Learn Anything Fast by Ali Abdaal.
"""


def test_relink_runs_the_ai_step_and_search(monkeypatch, capsys):
    p.NOTES_DIR.mkdir(parents=True)
    path = p.NOTES_DIR / "2026-12-08_learn.md"
    path.write_text(NOTE, encoding="utf-8")
    monkeypatch.setattr(p, "github_request", lambda path, params=None: (404, None))
    monkeypatch.setattr(p, "after_notes_change", lambda: None)
    monkeypatch.setattr(p, "ask_ollama_json", fake_ai([ali()]))
    sent = []
    monkeypatch.setattr(p, "youtube_search", fake_search([HIT], sent))
    before = [a["id"] for a in p.open_actions()]
    assert p.relink_note(path) == ("Learn faster", 1, 0, 0)
    text = path.read_text(encoding="utf-8")
    assert sent == ["Ali Abdaal How I Learn Anything Fast"]
    assert f"- How I Learn Anything Fast {LINK} · Ali Abdaal · 12:34" in text
    assert "- [ ] Try one study trick tonight 📅 2026-12-20\n" in text   # to-dos untouched
    assert [a["id"] for a in p.open_actions()] == before
    assert "- Some Tool — No link found" in text
    assert "youtube: extracted 1, searched 1, linked 1" in capsys.readouterr().out


def test_youtube_video_is_not_a_tool():
    assert p.tool_type("How I Learn Anything Fast", LINK) == "video"
    assert "video" not in p.TOOL_TYPES_SHOWN
    assert p.tool_type("Claude Code", "https://github.com/anthropics/claude-code") == "repo"


# ---- unverified links, title pairing, length pairing, unchecked links -------------------------

def test_exact_title_on_the_right_channel_with_a_wrong_length_is_kept_unverified(monkeypatch, capsys):
    monkeypatch.setattr(p, "youtube_search", fake_search([{**NAVAL, "title": "How to Get Rich"}]))
    hit = p.youtube_match("How to Get Rich", "Naval Ravikant", "Naval", p.parse_length("14:06"))
    assert hit["link"].endswith("naval000001") and hit["verified"] is False
    assert 'youtube: unverified: "How to Get Rich"' in capsys.readouterr().out
    res = [video("How to Get Rich")]
    p.find_youtube_links(res, [{"title": "How to Get Rich", "creator": "Naval Ravikant",
                                "channel": "Naval", "duration": "14:06"}])
    assert p.resource_line(res[0]).startswith("How to Get Rich (unverified) https://www.youtube.com/watch?v=naval000001")


def test_wrong_length_with_a_loose_title_or_another_creator_is_dropped(monkeypatch):
    monkeypatch.setattr(p, "youtube_search", fake_search([NAVAL]))       # 'How to Get Rich: Every Episode'
    assert p.youtube_match("How to Get Rich", "Naval Ravikant", "Naval", 846) is None
    monkeypatch.setattr(p, "youtube_search", fake_search([{**NAVAL, "title": "How to Get Rich", "channel": "Clips"}]))
    assert p.youtube_match("How to Get Rich", "Naval Ravikant", "", 846) is None
    assert p.youtube_match("How to Get Rich", "", "", 846) is None             # no creator: no proof


def test_a_verified_result_beats_an_unverified_one(monkeypatch):
    monkeypatch.setattr(p, "youtube_search", fake_search([
        {"id": "longer00001", "title": "Happiness", "channel": "Steve Cutts", "duration": 900},
        {"id": "right000001", "title": "Happiness", "channel": "Steve Cutts", "duration": 257}]))
    hit = p.youtube_match("Happiness", "Steve Cutts", "Steve Cutts", 257)
    assert hit["link"].endswith("right000001") and hit["verified"]


def test_card_title_pairs_with_a_line_that_contains_it():
    assert p._same_video_title("Happiness", "This is happiness")
    assert p._same_video_title("Learning how to learn | Barbara Oakley | TEDxOaklandUniversity",
                               "Learning how to learn", ("Barbara Oakley", "TEDx Talks"))
    assert not p._same_video_title("Claude Code in 10 minutes", "Claude Code")
    assert not p._same_video_title("Happiness", "Steve Cutts")


def test_line_with_another_title_pairs_by_creator(monkeypatch):
    sent = []
    monkeypatch.setattr(p, "youtube_search", fake_search([{**NAVAL, "title": "How to Get Rich"}], sent))
    res = [{"name": "Claude Code", "link": ""}, {"name": "Naval Ravikant on wealth", "link": ""}]
    assert p.find_youtube_links(res, [{"title": "How to Get Rich", "creator": "Naval Ravikant"}]) == (1, 1)
    assert res[0]["link"] == "" and res[1]["link"].endswith("naval000001")
    assert sent == ["Naval Ravikant How to Get Rich"]


def test_video_links_from_past_notes_are_not_reused(monkeypatch):
    monkeypatch.setattr(p, "all_tools", lambda: [
        ("Learning how to learn", "https://www.youtube.com/watch?v=oldnote0001", 1, "video"),
        ("Some Repo", "https://github.com/a/some-repo", 1, "repo")])
    links = p.known_links()
    assert p.tool_key("Some Repo") in links and p.tool_key("Learning how to learn") not in links


def test_unchecked_youtube_link_is_replaced_by_a_verified_match(monkeypatch):
    monkeypatch.setattr(p, "youtube_search", fake_search([HIT]))
    res = [video(link="https://www.youtube.com/watch?v=madeup00001")]
    assert p.find_youtube_links(res, [ali()]) == (1, 1)
    assert p.resource_line(res[0]) == f"How I Learn Anything Fast {LINK} · Ali Abdaal · 12:34"


def test_unchecked_youtube_link_with_no_match_is_marked_unverified(monkeypatch, capsys):
    monkeypatch.setattr(p, "ask_ollama_json", fake_ai([ali()]))
    monkeypatch.setattr(p, "youtube_search", fake_search([]))
    res = p.link_youtube_videos([video(link="https://www.youtube.com/watch?v=madeup00001")], SAID)
    assert p.resource_line(res[0]) == "How I Learn Anything Fast (unverified) https://www.youtube.com/watch?v=madeup00001"
    res = p.link_youtube_videos([video(link="https://youtu.be/madeup00001")], "Install this tool.")
    assert res[0]["unverified"]                                    # no video words: still marked


def test_youtube_link_the_reel_shows_is_not_marked():
    res = p.mark_unchecked_youtube([video(link=LINK)], f"Link in the caption: {LINK}")
    assert not res[0].get("unverified")


def test_unchecked_link_found_again_becomes_a_finder_link(monkeypatch):
    monkeypatch.setattr(p, "youtube_search", fake_search([HIT]))
    res = [video(link="https://youtu.be/abc123def45")]
    p.find_youtube_links(res, [ali()])
    assert res[0]["channel"] == "Ali Abdaal" and not res[0]["unverified"]


SCREEN = """Life Changing YouTube Videos
14:06
How to Get Rich
Naval
3:35:37
Happiness
Steve Cutts
4:17"""


def test_lengths_only_come_from_the_cards_own_lines():
    # 3:35:37 sits between two cards: it is nobody's
    assert p.card_lengths(["How to Get Rich", "Happiness"], SCREEN) == [[846], [257]]
    assert p.card_lengths(["The Power of Delusional Self Belief"], SCREEN) == [[]]


def test_ai_length_from_another_card_is_dropped_and_logged(monkeypatch, capsys):
    seen = []

    def match(title, creator="", channel="", duration=0):
        seen.append((title, duration))
    monkeypatch.setattr(p, "youtube_match", match)
    monkeypatch.setattr(p, "ask_ollama_json", fake_ai([
        {"title": "Happiness", "creator": "Steve Cutts", "channel": "Steve Cutts", "duration": "4:17"},
        {"title": "How to Get Rich", "creator": "Naval", "channel": "Naval", "duration": "3:35:37"}]))
    p.link_youtube_videos([video("Happiness"), video("How to Get Rich")], "Watch these videos\n" + SCREEN)
    assert seen == [("Happiness", 257), ("How to Get Rich", 0)]
    out = capsys.readouterr().out
    assert 'youtube: lengths near "Happiness": 4:17; AI said 4:17, used 4:17' in out
    assert 'youtube: lengths near "How to Get Rich": 14:06; AI said 3:35:37, used none' in out


def relink_note_with(line, monkeypatch, results):
    p.NOTES_DIR.mkdir(parents=True, exist_ok=True)
    path = p.NOTES_DIR / "2026-12-08_learn.md"
    path.write_text(NOTE.replace("- How I Learn Anything Fast — No link found", line), encoding="utf-8")
    monkeypatch.setattr(p, "github_request", lambda path, params=None: (404, None))
    monkeypatch.setattr(p, "after_notes_change", lambda: None)
    monkeypatch.setattr(p, "ask_ollama_json", fake_ai([ali()]))
    monkeypatch.setattr(p, "youtube_search", fake_search(results))
    return path


def test_relink_replaces_an_unverified_link_with_a_verified_match(monkeypatch):
    path = relink_note_with("- How I Learn Anything Fast (unverified) https://www.youtube.com/watch?v=wrongvideo1"
                            " · Ali Abdaal · 20:00", monkeypatch, [HIT])
    assert p.relink_note(path)[1:] == (0, 1, 0)
    assert f"- How I Learn Anything Fast {LINK} · Ali Abdaal · 12:34\n" in path.read_text(encoding="utf-8")


def test_relink_keeps_an_unverified_link_when_the_new_match_is_no_surer(monkeypatch):
    line = "- How I Learn Anything Fast (unverified) https://www.youtube.com/watch?v=wrongvideo1 · Ali Abdaal · 20:00"
    other = {**HIT, "id": "another0001", "duration": 99}     # the same title and channel, a third length
    path = relink_note_with(line, monkeypatch, [other])
    monkeypatch.setattr(p, "ask_ollama_json", fake_ai([{**ali(), "duration": "12:34"}]))
    text = NOTE.replace("- How I Learn Anything Fast — No link found", line) + "12:34\n"
    path.write_text(text.replace("Go watch", "How I Learn Anything Fast\nGo watch"), encoding="utf-8")
    assert p.relink_note(path) == ("Learn faster", 0, 0, 0)
    assert line in path.read_text(encoding="utf-8")


def test_relink_checks_a_link_the_finder_never_set(monkeypatch):
    path = relink_note_with("- How I Learn Anything Fast https://www.youtube.com/watch?v=madeup00001",
                            monkeypatch, [])
    assert p.relink_note(path) == ("Learn faster", 0, 0, 0)
    assert ("- How I Learn Anything Fast (unverified) https://www.youtube.com/watch?v=madeup00001\n"
            in path.read_text(encoding="utf-8"))


def test_watch_todo_gets_no_unverified_link():
    res = [{"name": "Happiness", "link": LINK, "channel": "Steve Cutts", "unverified": True}]
    assert p.add_watch_link("Watch Happiness by Steve Cutts", res) == "Watch Happiness by Steve Cutts"
    res[0]["unverified"] = False
    assert p.add_watch_link("Watch Happiness by Steve Cutts", res).endswith(LINK)


def test_title_pairs_first_so_a_creator_fallback_cannot_take_another_cards_line(monkeypatch):
    sent = []
    monkeypatch.setattr(p, "youtube_search", fake_search([], sent))
    res = [{"name": "Naval Ravikant on happiness", "link": ""}, {"name": "Naval Ravikant on wealth", "link": ""}]
    p.find_youtube_links(res, [{"title": "How to Get Rich", "creator": "Naval Ravikant"},
                               {"title": "Naval Ravikant on happiness", "creator": "Naval Ravikant"}])
    assert sent == ["Naval Ravikant How to Get Rich", "Naval Ravikant Naval Ravikant on happiness"]


def test_a_title_said_in_the_long_transcript_line_is_no_card():
    speech = "Today I share Happiness and more videos that changed my life " * 3
    assert p.card_lengths(["Happiness"], speech + "\n14:06\nHow to Get Rich") == [[]]


# ---- /relink re-checks verified links: replace only a clearly better video ------------------

OAKLEY = CARDS[2][0]                       # 'Learning how to learn | Barbara Oakley | TEDxOaklandUniversity'
PROMO = {"id": "promo000239", "title": "Learning How to Learn", "channel": "Barbara Oakley", "duration": 159}
TALK = {"id": "talk0001751", "title": OAKLEY, "channel": "TEDx Talks", "duration": 1071}
TITLES = {"promo000239": PROMO["title"], "talk0001751": OAKLEY, "abc123def45": HIT["title"]}


def relink_checked(line, card, results, monkeypatch, titles=TITLES):
    path = relink_note_with(line, monkeypatch, results)
    monkeypatch.setattr(p, "ask_ollama_json", fake_ai([card]))
    looked_up = []
    monkeypatch.setattr(p, "youtube_title", lambda vid: looked_up.append(vid) or titles.get(vid, ""))
    return path, looked_up


def test_relink_replaces_a_promo_clip_shown_with_creator_and_length(monkeypatch, capsys):
    line = "- Learning how to learn https://www.youtube.com/watch?v=promo000239 · Barbara Oakley · 2:39"
    card = {"title": OAKLEY, "creator": "Barbara Oakley", "channel": "TEDx Talks", "duration": "17:51"}
    path, looked_up = relink_checked(line, card, [PROMO, TALK], monkeypatch)
    assert p.relink_note(path)[1:] == (0, 1, 0)
    text = path.read_text(encoding="utf-8")
    assert "- Learning how to learn https://www.youtube.com/watch?v=talk0001751 · TEDx Talks · 17:51\n" in text
    assert looked_up == ["promo000239"]                         # only the old video's ID is looked up
    out = capsys.readouterr().out
    assert "youtube: replaced promo000239 -> talk0001751, title score 0.53 -> 1.00" in out


def test_relink_keeps_a_correct_link_when_the_ai_title_is_short(monkeypatch):
    line = "- Learning how to learn https://www.youtube.com/watch?v=talk0001751 · TEDx Talks · 17:51"
    card = {"title": "Learning how to learn", "creator": "Barbara Oakley"}
    path, _ = relink_checked(line, card, [PROMO], monkeypatch)   # the promo fits the short title at 1.00 too
    assert p.relink_note(path) == ("Learn faster", 0, 0, 0)
    assert line + "\n" in path.read_text(encoding="utf-8")


def test_relink_keeps_the_link_when_two_videos_by_the_creator_score_the_same(monkeypatch):
    line = f"- How I Learn Anything Fast {LINK} · Ali Abdaal · 12:34"
    twin = {**HIT, "id": "reupload001"}                         # same title, same channel
    path, _ = relink_checked(line, ali(), [twin], monkeypatch, {**TITLES, "reupload001": HIT["title"]})
    assert p.relink_note(path) == ("Learn faster", 0, 0, 0)
    assert line + "\n" in path.read_text(encoding="utf-8")


def test_relink_keeps_a_verified_link_whose_title_cannot_be_read(monkeypatch):
    line = "- Learning how to learn https://www.youtube.com/watch?v=promo000239 · Barbara Oakley · 2:39"
    card = {"title": OAKLEY, "creator": "Barbara Oakley", "channel": "TEDx Talks"}
    path, _ = relink_checked(line, card, [PROMO, TALK], monkeypatch, titles={})   # offline: no old title
    assert p.relink_note(path)[1:] == (0, 0, 0)
    assert line + "\n" in path.read_text(encoding="utf-8")
