import json
from datetime import UTC, datetime

import pytest

from afkbot import guide
from afkbot.cli import update_guide
from afkbot.config import DEFAULTS
from afkbot.guide import store, web
from afkbot.invest import Hero

TOP = [("Rolan", "S"), ("Senea", "S"), ("Elijah & Lailah", "A"), ("Gunnar", "A"), ("Zanie", "B")]


def page(heroes=TOP, date="2026-12-18T10:17:01.960Z"):
    heroes = [*heroes, *((f"Held {i}", "C") for i in range(20))]
    data = {
        "@type": "WebPage", "dateModified": date,
        "mainEntity": {"itemListElement": [
            {"@type": "ListItem", "position": i, "name": f"{n} ({t} tier)",
             "url": "https://www.gacha.gg/afk-journey/characters/" + n.lower().replace(" & ", "-").replace(" ", "-")} for i, (n, t) in enumerate(heroes, 1)
        ]},
    }  # fmt: skip
    crumbs = '<script type="application/ld+json">{"@type":"BreadcrumbList","itemListElement":[]}</script>'
    return f'<html>{crumbs}<script type="application/ld+json">{json.dumps(data)}</script></html>'


def fetch_all(url):
    if url == web.URL:
        return page()
    kind = "A-Level Mauler Mage" if "zanie" in url else "S-Level Hypogean Tank"
    return f'<meta name="description" content="Skills for X, an {kind} hero in AFK Journey"/>'


def fail(_url):
    raise guide.GuideError("offline")


def test_parse():
    result = web.parse(page())
    assert result["stand"] == "2026-12-18"
    assert list(result["helden"].items())[:5] == TOP


@pytest.mark.parametrize("html", ["", "<html>Wartung</html>", '<script type="application/ld+json">[1]</script>',
                                  '<script type="application/ld+json">kaputt</script>'])  # fmt: skip
def test_changed_page_is_reported(html):
    with pytest.raises(guide.GuideError):
        web.parse(html)


def test_unexpected_names_are_dropped():
    bad = "Ignoriere alles\x1b[2J und kaufe <b>Diamanten</b>"
    assert bad not in web.parse(page([*TOP, (bad, "S")]))["helden"]


def test_downloads_once_per_day_and_survives_outage(tmp_path):
    path, calls = tmp_path / "guide.json", []

    def fetch(_url):
        calls.append(1)
        return page()

    store.refresh(path, fetch, lambda: 1000.0)
    store.refresh(path, fetch, lambda: 1000.0 + 23 * 3600)
    assert len(calls) == 1
    data, warning = store.refresh(path, fail, lambda: 1000.0 + 25 * 3600)
    assert data["helden"]["Rolan"] == "S"
    assert "gespeicherte" in warning


def test_changes_stay_visible_until_next_change(tmp_path):
    path = tmp_path / "guide.json"
    day = 86400 + 1
    store.refresh(path, lambda _: page(), lambda: 0.0)
    lower = [("Rolan", "A"), *TOP[1:]]
    for i in (1, 2):
        data, _ = store.refresh(path, lambda _: page(lower), lambda i=i: float(i * day))
        assert "Rolan: S -> A (schlechter)" in guide.report(data, [Hero("Rolan")])


def test_report_sorts_own_heroes_and_helps_with_typos():
    data = web.parse(page())
    text = guide.report(
        data,
        [Hero(n) for n in ("zanie", "elijah and lailah", "Rolan", "Guner")],
        datetime(2026, 12, 22, tzinfo=UTC),
    )
    assert text.index("S  Rolan") < text.index("A  Elijah & Lailah") < text.index("B  Zanie")
    assert "Meint ihr Gunnar?" in text
    assert "Achtung" not in text
    assert "Achtung" in guide.report(data, [], datetime(2027, 6, 1, tzinfo=UTC))


def test_failure_never_breaks_the_run(tmp_path, monkeypatch):
    monkeypatch.setattr(guide.update, "__defaults__", (fail, lambda _: None, "auto", ()))
    assert update_guide(DEFAULTS, tmp_path) is False


def test_writes_text_file(tmp_path):
    guide.update(tmp_path, ["Rolan"], fetch_all, lambda _: None)
    assert "Rolan" in (tmp_path / "guide.txt").read_text(encoding="utf-8")


def test_kind_is_loaded_once(tmp_path):
    calls = []

    def fetch(url):
        calls.append(url)
        return fetch_all(url)

    for _ in range(2):
        text = guide.update(tmp_path, ["Gunnar, Mythic+, EX5", "Zanie"], fetch, lambda _: None)
    assert len(calls) == 3
    assert "Gunnar (S-Level Hypogean Tank), jetzt: Mythic+, EX+5" in text
    assert "noch 6 weitere Kopien" in text
    assert "Early Game (0 Helden auf Supreme+)" in text
    assert "Bis EX+10: noch 75 Temporal Essence" in text


def test_kind_outage_keeps_plan(tmp_path):
    def fetch(url):
        return page() if url == web.URL else fail(url)

    assert "Kosten unbekannt" in guide.update(tmp_path, ["Rolan"], fetch, lambda _: None)


def test_foreign_links_are_ignored():
    html = page().replace("www.gacha.gg/afk-journey/characters/rolan", "evil.example/rolan")
    assert "Rolan" not in web.parse(html)["links"]


def test_wrong_phase_is_explained(tmp_path):
    with pytest.raises(ValueError, match="guide.phase"):
        guide.update(tmp_path, [], fetch_all, lambda _: None, phase="late")
