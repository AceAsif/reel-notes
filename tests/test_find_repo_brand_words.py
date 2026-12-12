"""GitHub search for a tool name: brand words like 'Claude' do not block the right repo,
a wrong repo is never taken to fill the line, and every lookup is logged without note text."""
import pytest
import processor as p


def repo(full, stars):
    owner, name = full.split("/")
    return {"name": name, "owner": {"login": owner}, "stargazers_count": stars,
            "html_url": f"https://github.com/{full}", "description": "", "pushed_at": "2026-11-01"}


# shaped like real GitHub answers for these searches
RESULTS = {
    "Claude Trader Skill": [repo("Vickey-vijay/Claude-Skill-BTC-Trader", 1),
                            repo("mercan700/claude-stock-trader-skills", 1)],
    "Trader Skill": [repo("Jakeschincariol/day-trader-skill", 11851), repo("Jakeschincariol/trader-skill", 2508),
                     repo("Allencake/mit-trader-skill", 158)],
    "Claude Trader": [repo("J0shusmc/Claude-Trader-NinjaTrader", 72), repo("El-Bach/claude-trader", 32)],
    "Trader": [repo("nautechsystems/nautilus_trader", 32222), repo("timercrack/trader", 8503),
               repo("Jakeschincariol/day-trader-skill", 11851)],
}


def fake_github(results, sent):
    def fake(path, params=None):
        assert path == "/search/repositories"
        query = params["q"].removesuffix(" in:name")
        sent.append(query)
        return 200, {"items": results.get(query, [])}
    return fake


@pytest.mark.parametrize("name", ["Claude Trader Skill", "Trader Skill Repo", "Trader Skill",
                                  "Claude Trader Skill Repo"])
def test_all_four_names_find_trader_skill(monkeypatch, name, capsys):
    sent = []
    monkeypatch.setattr(p, "github_request", fake_github(RESULTS, sent))
    info = p.find_repo(name, "secret note text")
    assert info["link"] == "https://github.com/Jakeschincariol/trader-skill" and not info.get("unverified")
    assert sent[-1] == "Trader Skill"
    log = capsys.readouterr().out
    assert f'repo lookup: "{name}" searched' in log and "found Jakeschincariol/trader-skill (exact name" in log
    assert "secret" not in log and all("secret" not in q for q in sent)


def test_skill_name_never_takes_a_plain_repo(monkeypatch, capsys):
    # trader-skill is not in the results: 'trader' and 'nautilus_trader' must not fill the line
    results = {**RESULTS, "Trader Skill": [repo("Jakeschincariol/day-trader-skill", 11851)]}
    sent = []
    monkeypatch.setattr(p, "github_request", fake_github(results, sent))
    assert p.find_repo("Trader Skill", "") is None
    assert sent == ["Trader Skill", "Trader"]
    log = capsys.readouterr().out
    assert "no match: rejected timercrack/trader (8503 stars, a skill name needs a skill repo)" in log


def test_the_owner_name_is_not_a_match(monkeypatch):
    monkeypatch.setattr(p, "github_request", fake_github({"Jakeschincariol": [repo("Jakeschincariol/trader-skill", 2508)]}, []))
    assert p.find_repo("Jakeschincariol", "") is None


def test_brand_word_kept_when_only_one_word_is_left(monkeypatch):
    sent = []
    monkeypatch.setattr(p, "github_request", fake_github({"Code": [repo("someone/code", 9000)]}, sent))
    assert p.find_repo("Claude Code", "") is None
    assert sent == ["Claude Code"]                  # 'Code' alone is never searched


def test_rate_limit_is_logged_and_stops(monkeypatch, capsys):
    monkeypatch.setattr(p, "github_request", lambda path, params=None: (403, None))
    assert p.find_repo("Claude Trader Skill", "") is None
    assert 'searched "Claude Trader Skill"; 0 candidates; stopped: GitHub rate limit' in capsys.readouterr().out


def test_skipped_lookup_is_logged(capsys):
    res = [{"name": "Claude Trader Skill", "link": "", "unverified": True}]
    p.enrich_with_github(res, "tech", "secret text, on github")
    log = capsys.readouterr().out
    assert 'repo lookup: "Claude Trader Skill" searched none; 0 candidates; skipped: the name is not in the reel' in log
    assert "secret" not in log
