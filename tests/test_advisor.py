import csv
from datetime import datetime, timedelta

import pytest

from afkbot import guide
from afkbot.guide import advisor, store, web
from afkbot.guide.report import make_plan
from afkbot.invest import parse_entry
from afkbot.tasks.roster import count_readings

NOW = datetime(2026, 12, 22, 18, 0)
TIERS = {"Rolan": "S", "Senea": "S", "Gunnar": "A", "Zanie": "B", "Kruger": "C"}
KINDS = {
    "Rolan": "S-Level Celestial Support", "Senea": "S-Level Graveborn Marksman",
    "Gunnar": "S-Level Hypogean Tank", "Zanie": "A-Level Lightbearer Marksman",
}  # fmt: skip


def ranking(**changes):
    return {
        "stand": "2026-12-18", "geprueft": NOW.timestamp() - 3600, "helden": TIERS, "arten": KINDS, **changes,
    }  # fmt: skip


def roster(ranks=None, readings=2, days=1, complete=True):
    ranks = {"Rolan": "Supreme", "Senea": "Epic", "Gunnar": "Mythic+", "Zanie": "Legendary"} | (ranks or {})
    heroes = [{"name": n, "aufstieg": r, "ex": 0, "gleich_gelesen": readings} for n, r in ranks.items()]
    scanned = (NOW - timedelta(days=days)).timestamp()
    return {"gescannt": scanned, "stand": "x", "vollstaendig": complete, "helden": heroes}


def advise(scan, own=(), ranks=None, phase="mittel"):
    own = [parse_entry(text) for text in own]
    ranks = ranks or ranking()
    heroes = store.merge_heroes(scan, own)
    return advisor.advise(ranks, make_plan(ranks, heroes), heroes, scan, own, phase, NOW)


def test_suggests_one_step_with_cost_of_next_tier_only():
    step = advise(roster()).step
    assert (step.hero.name, step.next_tier, step.goal) == ("Rolan", "Supreme+", "Supreme+")
    assert (step.copies, step.acorns) == (4, 0)
    step = advise(roster({"Rolan": "Supreme+", "Gunnar": "Supreme+"})).step
    assert (step.hero.name, step.next_tier, step.goal) == ("Senea", "Epic+", "Supreme+")
    assert step.copies == 1


def test_early_game_follows_the_team():
    advice = advise(roster(), phase="auto")
    assert advice.phase == "Early Game"
    assert (advice.step.hero.name, advice.step.next_tier) == ("Senea", "Epic+")


@pytest.mark.parametrize(("scan", "ranks", "reason"), [
    ({}, None, "noch keinen Helden-Scan"),
    (roster(days=8), None, "älter als 7 Tage"),
    (roster(complete=False), None, "nicht vollständig"),
    (roster({"Gunnar": None}), None, "nicht gelesen bei: Gunnar"),
    (roster(readings=1), None, "erst einmal so gelesen"),
    (roster(), ranking(geprueft=NOW.timestamp() - 4 * 86400), "nicht aktualisieren"),
    (roster(), ranking(stand="2026-09-01"), "älter als 60 Tage"),
    (roster(), ranking(arten={}), "Seltenheit unbekannt"),
    (roster({n: "Paragon 4" for n in KINDS}), None, "kein Aufstieg sinnvoll"),
])  # fmt: skip
def test_no_suggestion_when_in_doubt(scan, ranks, reason):
    advice = advise(scan, ranks=ranks)
    assert advice.step is None
    assert reason in " ".join(advice.lines())


def test_unread_weak_heroes_only_matter_for_the_phase():
    assert advise(roster({"Kruger": None})).step
    unread = {f"Schwach {i}": None for i in range(5)}
    advice = advise(roster(unread), phase="auto")
    assert "Spielphase ist unklar" in " ".join(advice.doubts)


def test_own_entry_confirms_or_contradicts():
    assert advise(roster(readings=1), own=["Rolan, Supreme"]).step.hero.name == "Rolan"
    advice = advise(roster(), own=["Rolan, Mythic+"])
    assert "Rolan: eigene-config.toml sagt Mythic+, der Scan Supreme." in advice.doubts


def test_readings_are_counted():
    def hero(rank, **more):
        return {"name": "Rolan", "aufstieg": rank, "ex": 0, **more}

    first = count_readings([hero("Mythic")], [])
    second = count_readings([hero("Mythic")], first)
    assert [h[0]["gleich_gelesen"] for h in (first, second)] == [1, 2]
    assert count_readings([hero("Mythic+")], second)[0]["gleich_gelesen"] == 1
    assert count_readings([hero(None)], [hero(None, gleich_gelesen=5)])[0]["gleich_gelesen"] == 1


def read_csv(folder):
    with (folder / advisor.FILE).open(encoding="utf-8-sig", newline="") as file:
        return list(csv.reader(file, delimiter=";"))


def test_history_keeps_changes_and_human_answers(tmp_path):
    advisor.record(tmp_path, advise(roster()), NOW)
    path = tmp_path / advisor.FILE
    path.write_text(path.read_text(encoding="utf-8").rstrip() + "ja\n", encoding="utf-8")
    advisor.record(tmp_path, advise(roster()), NOW + timedelta(days=1))
    advisor.record(tmp_path, advise({}), NOW + timedelta(days=2))
    rows = read_csv(tmp_path)
    assert rows[0] == list(advisor.COLUMNS)
    assert rows[1] == [
        "22.12.2026 18:00",
        "Rolan",
        "Supreme",
        "Supreme+",
        "4",
        "0",
        "Ziel Supreme+, Mid Game",
        "ja",
    ]
    assert rows[2][3] == "kein Vorschlag"
    assert len(rows) == 3


def test_locked_history_does_not_break_the_guide(tmp_path):
    (tmp_path / advisor.FILE).mkdir()  # lässt sich nicht als Datei öffnen
    advisor.record(tmp_path, advise(roster()), NOW)


def test_shown_in_guide_text(tmp_path):
    from test_guide import fetch_all

    text = guide.update(tmp_path, ["Rolan, Supreme"], fetch_all, lambda _: None)
    assert "Probelauf: Der Bot würde gerade niemanden aufsteigen lassen." in text
    assert read_csv(tmp_path)[1][3] == "kein Vorschlag"
    assert web.URL in text


def test_trust_counts_human_answers(tmp_path):
    path = tmp_path / advisor.FILE
    line = "22.12.2026 18:00;Rolan;Supreme;Supreme+;4;0;Ziel;{}\n"
    none = f"22.12.2026 18:00;;;{advisor.NO_ADVICE};;;Grund;\n"
    assert advisor.trust(tmp_path).confirmed == 0
    path.write_text(
        "Kopf\n"
        + line.format("ja")
        + none
        + line.format("")
        + line.format("ja")
        + line.format("Ja ").replace("Rolan", "Fay"),
        encoding="utf-8",
    )
    assert advisor.trust(tmp_path).confirmed == 2  # Rolan zählt nur einmal
    assert "2 von 3" in advisor.trust(tmp_path).text
    with path.open("a", encoding="utf-8") as file:
        file.write(line.format("nein") + line.format("ja"))
    assert advisor.trust(tmp_path).confirmed == 1
    assert not advisor.trust(tmp_path).enough


def test_file_saved_by_excel_stays_usable(tmp_path):
    advisor.record(tmp_path, advise(roster()), NOW)
    path = tmp_path / advisor.FILE
    path.write_bytes(path.read_text(encoding="utf-8-sig").encode("cp1252"))
    advisor.record(tmp_path, advise({}), NOW)
    text = path.read_bytes().decode("cp1252")
    assert "Nächster Aufstieg" in text
    assert "kein Vorschlag" in text
