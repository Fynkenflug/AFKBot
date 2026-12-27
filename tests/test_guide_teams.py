from datetime import date, timedelta

import pytest
from test_team import entry

from afkbot.guide import store, teams
from afkbot.guide.modes import ARENA, STAGES, TIERS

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
    known |= {"senea", "velara"}  # neuer als die Einstufung je Modus
    for mode in teams.TEAMS:
        for guide_team in teams.TEAMS[mode]:
            assert len({store.key(n) for n in guide_team.heroes}) == 5
            assert {store.key(n) for n in guide_team.heroes} <= known
