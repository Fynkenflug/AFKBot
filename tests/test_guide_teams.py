from datetime import date, timedelta

import pytest
from test_team import entry

from afkbot.guide import store, teams
from afkbot.guide.modes import ARENA, STAGES, TIERS
from afkbot.invest import Hero

TODAY = date(2026, 12, 24)
SHEMIRA = {"Ulmus": "Tank", "Eironn": "Rogue", "Bonnie": "Marksman", "Daimon": "Tank", "Shemira": "Mage"}
KINDS = {name: f"A-Level Graveborn {role}" for name, role in SHEMIRA.items()}


def own(*without, **more):
    roles = {n: r for n, r in SHEMIRA.items() if n not in without} | more
    return [entry(name, "B", role) for name, role in roles.items()]


def names(result):
    return {e[0].name for e in result[0]}


def test_complete_guide_team_beats_the_ranking():
    heroes = [*own(), entry("Frieren", "S", "Mage"), entry("Solise", "S", "Support")]
    result = teams.choose(STAGES, heroes, KINDS, today=TODAY)
    assert names(result) == set(SHEMIRA)
    assert "allclash.com" in result[1]


def test_one_missing_hero_is_replaced_by_the_best_of_the_same_class():
    heroes = [*own("Shemira"), entry("Aurora", "A", "Mage"), entry("Cassadee", "C", "Mage"),
              entry("Silven", "S", "Marksman")]  # fmt: skip
    result = teams.choose(STAGES, heroes, KINDS, today=TODAY)
    assert names(result) == {"Ulmus", "Eironn", "Bonnie", "Daimon", "Aurora"}
    assert "Aurora statt Shemira" in result[1]


@pytest.mark.parametrize("without", [("Shemira",), ("Shemira", "Eironn")])
def test_otherwise_the_ranking_decides(without):
    heroes = [*own(*without), entry("Silven", "S", "Marksman"), entry("Solise", "S", "Support")]
    result = teams.choose(STAGES, heroes, KINDS, today=TODAY)
    assert "Rangliste" in result[1]
    assert {"Silven", "Solise"} < names(result)


def test_unknown_class_of_the_missing_hero_means_no_guess():
    heroes = [*own("Shemira"), entry("Aurora", "A", "Mage"), entry("Solise", "S", "Support")]
    assert "Rangliste" in teams.choose(STAGES, heroes, {}, today=TODAY)[1]
    assert teams.almost_complete([n for n in SHEMIRA if n != "Shemira"]) in (["Shemira"], [])


def test_old_teams_are_no_longer_used():
    later = TODAY + timedelta(days=2 * teams.MAX_AGE_DAYS)
    assert teams.current(STAGES, later) == []
    assert "Rangliste" in teams.choose(STAGES, own(), KINDS, today=later)[1]


def test_tower_and_other_mode_do_not_use_the_stages_team():
    assert "Rangliste" in teams.choose(STAGES, own(), KINDS, "Graveborn", today=TODAY)[1]
    assert "Rangliste" in teams.choose(ARENA, own(), KINDS, today=TODAY)[1]


def test_given_heroes_leave_no_room_for_a_guide_team():
    result = teams.choose(STAGES, own(), KINDS, size=2, today=TODAY)
    assert len(result[0]) == 2
    assert "Rangliste" in result[1]


def test_teams_are_well_formed():
    known = {name for tiers in TIERS.values() for name in tiers}
    known |= {
        "senea",
        "velara",
        "marene",
        "aneva",
        "tephesia",
        "kazim",
        "baden",
        "valka",
    }  # neuer als die Einstufung je Modus
    for mode in teams.TEAMS:
        for guide_team in teams.TEAMS[mode]:
            assert len({store.key(n) for n in guide_team.heroes}) == 5
            assert {store.key(n) for n in guide_team.heroes} <= known


# Die Helden von MarmeladenSoos am 28.12.2026: Kein Guide-Team ist vollständig.
MINE = [
    ("Hugin", "S+", "Lightbearer Support", "Epic+"), ("Senea", "S", "Graveborn Marksman", "Legendary"),
    ("Thador", "S", "Wilder Tank", "Legendary"), ("Faramor", "S", "Wilder Rogue", "Epic"),
    ("Silven", "S", "Lightbearer Marksman", "Epic"), ("Solise", "S", "Wilder Support", "Epic"),
    ("Eironn", "S", "Wilder Rogue", "Epic"), ("Cyran", "S", "Lightbearer Mage", "Epic"),
    ("Daimon", "A+", "Graveborn Tank", "Legendary+"), ("Aurora", "A+", "Celestial Mage", "Legendary"),
    ("Shadewing", "A+", "Graveborn Rogue", "Epic+"),
]  # fmt: skip


def mine():
    return [(Hero(n, ascension, 0), tier, f"S-Level {kind}") for n, tier, kind, ascension in MINE]


def test_options_start_with_the_guide_and_end_with_the_plain_ranking():
    found = teams.options(mine(), {}, today=TODAY)
    assert names(found[0]) == {"Thador", "Eironn", "Daimon", "Senea", "Solise"}
    assert "Guide prydwen.gg" in found[0][1]
    assert names(found[-1]) == {"Thador", "Hugin", "Senea", "Faramor", "Silven"}
    assert len({teams.team_key(option[0]) for option in found}) == len(found) == 4


def test_complete_guide_team_is_the_first_option():
    assert "allclash.com" in teams.options([*own(), *mine()[:6]], KINDS, today=TODAY)[0][1]


def test_last_winner_comes_first_and_losers_are_skipped(tmp_path):
    first, second = (teams.team_key(o[0]) for o in teams.options(mine(), {})[:2])
    assert teams.team_key(teams.pick(tmp_path, mine(), {})[0]) == first
    teams.save_best(tmp_path, second)
    chosen, why = teams.pick(tmp_path, mine(), {})
    assert (teams.team_key(chosen), why) == (second, teams.LAST_WINNER)
    assert teams.team_key(teams.pick(tmp_path, mine(), {}, {second})[0]) == first
    everyone = {teams.team_key(o[0]) for o in teams.options(mine(), {})}
    assert teams.pick(tmp_path, mine(), {}, everyone) == ([], "")


def test_former_winner_becomes_the_second_team(tmp_path):
    third, last = (teams.team_key(o[0]) for o in teams.options(mine(), {})[2:4])
    for winner in (third, last, last):
        teams.save_best(tmp_path, winner)
    assert teams.team_key(teams.pick(tmp_path, mine(), {})[0]) == last
    assert teams.team_key(teams.pick(tmp_path, mine(), {}, {last})[0]) == third


def test_winner_with_a_missing_hero_or_a_broken_file_is_ignored(tmp_path):
    teams.save_best(tmp_path, frozenset({"unbekannt"}))
    assert "Guide" in teams.pick(tmp_path, mine(), {})[1]
    (tmp_path / teams.BEST_FILE).write_text("kaputt", encoding="utf-8")
    assert teams.load_best(tmp_path) == frozenset()


def test_arena_counts_ascensions_without_a_guide_team():
    chosen, why = teams.choose(ARENA, mine(), {}, today=TODAY)
    assert "Aufstieg" in why
    assert {"Daimon", "Senea"} < names((chosen, why))
