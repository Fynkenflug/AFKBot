import pytest

from afkbot.invest import (
    Hero,
    Phase,
    advice,
    ascension_cost,
    describe,
    ex_cost,
    find_phase,
    next_ascensions,
    next_steps,
    parse_entry,
    targets,
)

MID = Phase("mittel", "Test")


@pytest.mark.parametrize(("group", "copies", "acorns"), [
    ("A-Level", 63, 200), ("S-Level", 7, 350), ("Celestial/Hypogean", 13, 0),
])  # fmt: skip
def test_totals_match_published_sums(group, copies, acorns):
    assert ascension_cost(group, None, "Supreme+") == (copies, acorns)


def test_ascension_never_negative():
    assert ascension_cost("S-Level", "Paragon 2", "Supreme+") == (0, 0)


def test_ex_cost():
    assert ex_cost(0, 25) == {"Tidal Essence": 150, "Temporal Essence": 275, "Twilight Essence": 625}
    assert ex_cost(5, 10) == {"Temporal Essence": 75}
    assert ex_cost(12, 15) == {"Temporal Essence": 120}
    assert not ex_cost(29, 25)


def test_parse_entry():
    assert parse_entry("Elijah & Lailah") == Hero("Elijah & Lailah")
    assert parse_entry("Gunnar, mythic+, EX5") == Hero("Gunnar", "Mythic+", 5)
    assert parse_entry("Rolan, Paragon 1, +25") == Hero("Rolan", "Paragon 1", 25)
    for bad in ("Gunnar, Mytic", "Gunnar, EX30", ", Mythic"):
        with pytest.raises(ValueError, match="guide.helden"):
            parse_entry(bad)


def test_targets_mid():
    hero = Hero("X", "Mythic")
    assert targets(hero, "S", "S-Level Wilder Mage", MID) == ("Supreme+", 15, 25)
    assert targets(hero, "B", "S-Level Celestial Mage", MID)[0] == "Supreme+"
    assert targets(hero, "B", "A-Level Mauler Mage", MID) == ("Mythic+", 10, 10)
    assert targets(Hero("X", "Mythic+"), "B", "A-Level Mauler Mage", MID)[0] == "Supreme+"
    assert targets(hero, "D", "", MID) == (None, 0, 0)


def test_order_is_broad_first_and_possible_first():
    steps = next_steps([
        (Hero("Neu", "Epic", 0), "S", "S-Level Wilder"),
        (Hero("Haupt", "Supreme+", 10), "S", "S-Level Wilder"),
        (Hero("Bereit", "Mythic+", 5), "A", "S-Level Mauler"),
        (Hero("Solide", "Mythic+", 0), "B", "A-Level Mauler"),
    ], MID)  # fmt: skip
    order = [s.split(". ")[1].split(":")[0] for s in steps[:4]]
    assert order == [
        "Bereit auf EX+10",
        "Neu auf EX+10 (braucht Mythic+)",
        "Solide auf EX+10",
        "Haupt auf EX+15",
    ]


def test_finished_hero_has_no_costs():
    text = "\n".join(describe(Hero("Rolan", "Supreme+", 25), "S", "S-Level Celestial Support", MID))
    assert "noch" not in text
    assert "Danach" not in text
    assert next_steps([(Hero("Rolan", "Supreme+", 25), "S", "")], MID) == []


@pytest.mark.parametrize(
    ("count", "key"), [(0, "frueh"), (4, "frueh"), (5, "mittel"), (24, "mittel"), (25, "spaet")]
)
def test_phase_from_supreme_count(count, key):
    heroes = [Hero(str(i), "Supreme+") for i in range(count)] + [Hero("x", "Mythic+")]
    assert find_phase([], heroes).key == key
    assert find_phase([], heroes, "mittel").key == "mittel"


def test_unknown_ascension_is_not_early_game():
    phase = find_phase([], [Hero("x")])
    assert phase.key == "mittel"
    assert "angenommen" in phase.reason


@pytest.mark.parametrize(("ranks", "paragon"), [
    ({"Supreme+": 24}, None), ({"Supreme+": 25}, "Paragon 1"), ({"Supreme+": 6, "Paragon 1": 19}, "Paragon 1"),
    ({"Supreme+": 5, "Paragon 1": 20}, "Paragon 2"), ({"Supreme+": 5, "Paragon 1": 5, "Paragon 2": 15}, "Paragon 3"),
])  # fmt: skip
def test_paragon_unlock(ranks, paragon):
    heroes = [Hero(f"{r}{i}", r) for r, n in ranks.items() for i in range(n)]
    assert find_phase([], heroes).paragon == paragon


def test_early_team_has_tank_and_support():
    entries = [
        (Hero("M1", "Epic"), "S", "S-Level Wilder Mage"), (Hero("M2", "Epic"), "S", "S-Level Wilder Mage"),
        (Hero("M3", "Epic"), "A", "S-Level Wilder Rogue"), (Hero("M4", "Epic"), "A", "S-Level Wilder Rogue"),
        (Hero("Sup", "Mythic+", 0), "B", "A-Level Wilder Support"), (Hero("Tank", "Epic"), "B", "A-Level Wilder Tank"),
        (Hero("Schwach", "Epic"), "C", "A-Level Wilder Tank"),
    ]  # fmt: skip
    phase = find_phase(entries, [e[0] for e in entries])
    assert phase.team == ("Tank", "Sup", "M1", "M2", "M3")
    steps = next_ascensions(entries, phase)
    assert steps[0].startswith("  1. Tank auf Mythic+: 39 weitere Kopien")
    assert steps[-1] == "  5. Sup auf Supreme+: 20 weitere Kopien, 200 Eicheln"
    assert all("M4" not in s and "Schwach" not in s for s in steps + next_steps(entries, phase, 99))
    assert "noch warten" in describe(*entries[3], phase)[1]
    assert not any("Twilight" in s for s in next_steps(entries, phase, 99))


def test_mid_game_prefers_nearly_finished():
    entries = [
        (Hero("Weit", "Epic"), "S", "S-Level Wilder Mage"), (Hero("Nah", "Supreme"), "A", "S-Level Wilder Mage"),
        (Hero("Fertig", "Supreme+"), "S", "S-Level Wilder Mage"), (Hero("Solide", "Supreme"), "B", "A-Level Wilder Mage"),
    ]  # fmt: skip
    names = [s.split(". ")[1].split(" auf")[0] for s in next_ascensions(entries, MID)]
    assert names == ["Nah", "Weit", "Solide"]


def test_late_game_paragon_only_for_best():
    entries = [
        (Hero("Top", "Supreme+", 25), "S", "S-Level Wilder Mage"),
        (Hero("B", "Supreme+", 10), "B", "A-Level Wilder Mage"),
    ]
    phase = Phase("spaet", "Test", supreme=30, paragon="Paragon 1")
    assert next_ascensions(entries, phase) == ["  1. Top auf Paragon 1: 6 weitere Kopien"]
    assert "Ziel: Paragon 1" in describe(*entries[0], phase)[1]
    done = (Hero("Top", "Paragon 1", 25), "S", "S-Level Wilder Mage")
    assert next_ascensions([done], phase) == []  # Paragon 2 ist noch gesperrt
    assert not any("noch" in line for line in describe(*done, phase))


def test_advice_for_every_phase():
    for key in ("frueh", "mittel", "spaet"):
        assert "Game" in advice(Phase(key, "Test", ("A",)))[0]
