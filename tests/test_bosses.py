from datetime import date, timedelta

import pytest
from test_guide_teams import mine, names
from test_team import entry

from afkbot.guide import bosses, faces, teams
from afkbot.guide.modes import ARENA, STAGES, TIERS, for_mode, tier_in
from afkbot.guide.store import key
from afkbot.invest import Hero

TODAY = date(2027, 1, 2)


@pytest.mark.parametrize(
    ("texts", "boss"),
    [
        (["Skyclops"], "Skyclops"),
        (["Epic", "Skyclopso"], "Skyclops"),  # 30.12.2026
        (["SnowStomper", "Common I Results in 12:30:22"], "Snow Stomper"),  # 27.12.2026
        (["KingCroaker"], "King Croaker"),
        (["Epic", "Results in 09:39:31", ""], ""),
        (["Snow"], ""),
        ([], ""),
    ],
)
def test_boss_is_read_from_the_screen(texts, boss):
    assert bosses.find(texts) == boss


def test_bosses_do_not_look_alike():
    for name in bosses.BOSSES:
        assert bosses.find([name]) == name


def test_all_names_are_heroes():
    known = {key(n) for n in faces.KNOWN} | {n for tiers in TIERS.values() for n in tiers}
    for guide_teams in (teams.TEAMS[ARENA], teams.TEAMS[STAGES]):
        known |= {key(n) for t in guide_teams for n in t.heroes}
    # Auf gacha.gg und afk.global genannt, in unseren Listen sonst nicht dabei
    known |= {key(n) for n in ("Aster", "Harak", "Berial")}
    for boss in bosses.BOSSES.values():
        assert boss.good | boss.avoid <= known
    for mode in teams.TEAMS:
        for team in teams.TEAMS[mode]:
            assert {key(n) for n in team.heroes} <= known
            assert len(set(team.heroes)) == 5


def test_stages_and_arena_keep_their_tiers():
    assert tier_in(STAGES, "Senea", "S") == "S"
    assert tier_in(STAGES, "Reinier", "A") == "A"
    assert tier_in(bosses.mode("Skyclops"), "Reinier", "A") == "S"


def tiers(boss, *heroes):
    return {e[0].name: e[1] for e in for_mode(list(heroes), bosses.mode(boss))}


def test_recommended_heroes_go_up_and_useless_ones_down():
    cecia, senea = entry("Cecia", "B", "Mage"), entry("Senea", "S", "Marksman")
    assert tiers("Skyclops", cecia)["Cecia"] == "S"
    assert tiers("", cecia)["Cecia"] == "B"
    assert tiers("Mirage Frostspike", senea)["Senea"] == "D"
    assert tiers("Novik", senea, entry("Eironn", "S", "Rogue")) == {"Senea": "S+", "Eironn": "D"}


def choose(boss, heroes, today=TODAY):
    mode = bosses.mode(boss)
    return teams.choose(mode, for_mode(heroes, mode), {}, today=today)


def test_complete_team_of_the_boss_comes_first():
    croaker = [entry(n, "A", "Mage") for n in ("Athalia", "Contess", "Frieren", "Rolan", "Senea")]
    result = choose("King Croaker", [*mine(), *croaker])
    assert names(result) == {"Athalia", "Contess", "Frieren", "Rolan", "Senea"}
    assert result[1] == "Guide gacha.gg"


def test_own_heroes_for_the_boss_when_no_team_fits():
    heroes = [*mine(), (Hero("Cecia", "Epic"), "B", "A-Level Graveborn Marksman")]
    result = choose("Skyclops", heroes)
    assert "Cecia" in names(result)
    assert len(result[0]) == 5 and "Fraktionsbonus" in result[1]
    assert "Cecia" not in names(choose("", heroes))


def test_no_melee_damage_against_novik():
    chosen = choose("Novik", mine())[0]
    assert not [e[0].name for e in chosen if e[2].endswith(("Rogue", "Warrior"))]
    assert "Senea" in {e[0].name for e in chosen}
    assert "Senea" not in names(choose("Mirage Frostspike", mine()))


def test_old_teams_end_but_recommendations_stay():
    later = TODAY + timedelta(days=400)
    assert teams.current(bosses.mode("Novik"), later) == []
    assert len(choose("Novik", mine(), later)[0]) == 5


def test_few_heroes_still_make_a_team():
    heroes = [entry("Cecia", "B", "Mage"), entry("Odie", "B", "Marksman")]
    assert names(choose("Skyclops", heroes)) == {"Cecia", "Odie"}
