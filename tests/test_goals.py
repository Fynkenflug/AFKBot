from datetime import date, timedelta

import pytest

from afkbot import guide
from afkbot.guide import goals, store, teams, wishlist
from afkbot.guide.report import report
from afkbot.invest import Hero, find_phase, plan_ascensions

TODAY = date(2026, 12, 28)
RANKING = {"Rolan": "S", "Gunnar": "S", "Frieren": "S", "Alna": "S", "Saida": "S", "Shemira": "A", "Eironn": "A",
           "Senea": "A", "Rowan": "A", "Solise": "A", "Thador": "B", "Ulmus": "B", "Koko": "C"}  # fmt: skip
STARTER = [Hero("Thador", "Epic", 0), Hero("Eironn", "Epic", 0), Hero("Ulmus", "Epic", 0)]


def pick(heroes=(), wishes=(), today=TODAY):
    return goals.choose(RANKING, list(heroes), list(wishes), today)


def names(found):
    return [goal.name for goal in found]


def test_main_team_is_the_one_with_the_least_missing():
    found = pick(STARTER)
    assert names(found)[:5] == ["Thador", "Eironn", "Ulmus", "Rowan", "Shemira"]
    assert [g.owned for g in found[:5]] == [True, True, True, False, False]
    assert "Hauptteam" in found[0].why


def test_further_ascended_heroes_decide_between_teams():
    heroes = [Hero("Gunnar", "Supreme", 0), Hero("Rolan", "Mythic+", 0), *STARTER[:2]]
    assert {"Gunnar", "Rolan", "Senea"} <= set(names(pick(heroes)))


def test_own_wishes_come_first_and_are_all_kept():
    found = pick(STARTER, ["koko", "Solise"])
    assert names(found)[:3] == ["Koko", "Solise", "Thador"]
    many = [*RANKING][:10]
    assert names(pick([], many))[:10] == many


def test_finished_hero_makes_room_for_the_next():
    before = names(pick(STARTER))
    after = names(pick([Hero("Thador", "Supreme+", 0), *STARTER[1:]]))
    assert "Thador" not in after
    assert len(before) == goals.MAX_GOALS
    assert set(after) - set(before)


def test_few_heroes_for_other_modes_are_added():
    why = [g.why for g in pick(STARTER)]
    assert "stark in Arena" in why
    assert len(why) <= goals.MAX_GOALS


def test_without_current_guide_team_modes_still_count():
    later = TODAY + timedelta(days=2 * teams.MAX_AGE_DAYS)
    found = pick(STARTER, today=later)
    assert found
    assert not any("Hauptteam" in g.why for g in found)


def test_typo_is_reported():
    assert goals.unknown_wishes(RANKING, [Hero("Neuer")], ["Rolann", "rolan", "Neuer"]) == ["Rolann"]


# ---- Wirkung auf den Plan ----

ENTRIES = [(Hero(n, "Epic", 0), RANKING[n], "S-Level Wilder " + role) for n, role in
           {"Rolan": "Support", "Gunnar": "Tank", "Frieren": "Mage", "Alna": "Mage", "Saida": "Mage",
            "Shemira": "Mage", "Solise": "Support"}.items()]  # fmt: skip
OWN = [e[0] for e in ENTRIES]


@pytest.mark.parametrize("phase", ["frueh", "mittel", "spaet"])
def test_goals_ascend_first_and_others_still_may(phase):
    wanted = ("Solise", "Shemira", "Fehlt")
    steps = [s.hero.name for s in plan_ascensions(ENTRIES, find_phase(ENTRIES, OWN, phase, wanted))]
    assert set(steps[:2]) == {"Solise", "Shemira"}
    without = {s.hero.name for s in plan_ascensions(ENTRIES, find_phase(ENTRIES, OWN, phase))}
    assert without <= set(steps)


def test_guide_text_names_goals_and_typos():
    data = {"stand": "2026-12-20", "helden": RANKING, "arten": {}}
    text = report(data, STARTER, goals=pick(STARTER, ["Koko"]), unknown=["Rolann"])
    assert "Koko (Stufe C, steigt nur von Hand auf): fehlt noch, euer Wunsch" in text
    assert "Thador (Stufe B, steigt nur von Hand auf): Epic, Hauptteam" in text
    assert "kenne ich nicht: Rolann" in text


def test_setting_reaches_guide_txt(tmp_path, monkeypatch):
    data = {"stand": "2026-12-20", "geprueft": 0, "helden": RANKING, "arten": {}}
    monkeypatch.setattr(store, "refresh", lambda *_a: (data, ""))
    monkeypatch.setattr(store, "add_kinds", lambda *_a: None)
    guide.update(tmp_path, ["Rolan, Epic"], wishes=["Saida"])
    text = (tmp_path / "guide.txt").read_text(encoding="utf-8")
    assert text.index("Zielhelden") < text.index("Saida (Stufe S): fehlt noch, euer Wunsch")


TIERS = {"Rowan": "B", "Gwyneth": "B", "Cyran": "B", "Peggy": "B", "Velara": "A", "Solise": "B", "Koko": "B",
         "Kordan": "B", "Odie": "B", "Vala": "C"}  # fmt: skip


def light(*heroes, wishes=()):
    return wishlist.choose(list(wishes), list(heroes), TIERS)["Lightbearer"]["S"][:2]


def test_wish_list_covers_all_factions():
    chosen = wishlist.choose([], [])
    assert set(chosen) == {"Lightbearer", "Mauler", "Wilder", "Graveborn"}
    assert all(len(names) >= wishlist.PER_LEVEL for levels in chosen.values() for names in levels.values())


def test_heroes_useful_with_one_copy_come_first_only_once():
    """Prydwen: Von Rowan genügt anfangs eine Kopie, danach zählt die normale Reihenfolge."""
    assert light() == ["Rowan", "Gwyneth"]
    assert light(Hero("Rowan", "Epic")) == ["Gwyneth", "Cyran"]


def test_finished_heroes_make_room():
    """Fynkenflug, 30.12.2026: Wer nach dem Guide fertig ist, muss ausgetauscht werden."""
    rowan = Hero("Rowan", "Epic")
    assert light(rowan, Hero("Gwyneth", "Supreme")) == ["Gwyneth", "Cyran"]
    assert light(rowan, Hero("Gwyneth", "Supreme+")) == ["Cyran", "Rowan"]


def test_own_wishes_go_first():
    assert light(wishes=["Vala"])[0] == "Vala"


def test_heroes_missing_in_the_daily_ranking_wait():
    assert wishlist.choose([], [], TIERS)["Mauler"]["A"][:3] == ["Kordan", "Koko", "Odie"]  # ohne Kruger


def test_paragon_brings_strong_heroes_back():
    many = [Hero(f"Held {i}", "Supreme+") for i in range(24)]
    wilder = lambda heroes: wishlist.choose([], heroes, TIERS)["Wilder"]["S"]  # noqa: E731
    assert "Velara" not in wilder([Hero("Velara", "Supreme+")])
    assert "Velara" in wilder([*many, Hero("Velara", "Supreme+")])
    assert "Velara" not in wilder([*many, Hero("Velara", "Paragon 4")])
