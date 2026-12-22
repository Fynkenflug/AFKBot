import pytest

from afkbot.invest import Hero, ascension_cost, describe, ex_cost, next_steps, parse_entry, targets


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


def test_targets():
    assert targets("S", "S-Level Wilder") == ("Supreme+", 15, 25)
    assert targets("B", "S-Level Celestial")[0] == "Supreme+"
    assert targets("B", "A-Level Mauler") == ("Mythic+", 10, 10)
    assert targets("D", "") == (None, 0, 0)


def test_order_is_broad_first_and_possible_first():
    steps = next_steps([
        (Hero("Neu", "Epic", 0), "S", "S-Level Wilder"),
        (Hero("Haupt", "Supreme+", 10), "S", "S-Level Wilder"),
        (Hero("Bereit", "Mythic+", 5), "A", "S-Level Mauler"),
        (Hero("Solide", "Mythic+", 0), "B", "A-Level Mauler"),
    ])  # fmt: skip
    order = [s.split(". ")[1].split(":")[0] for s in steps[:4]]
    assert order == ["Bereit auf EX+10", "Neu auf EX+10 (braucht Mythic+)", "Solide auf EX+10", "Haupt auf EX+15"]


def test_finished_hero_has_no_costs():
    text = "\n".join(describe(Hero("Rolan", "Supreme+", 25), "S", "S-Level Celestial"))
    assert "noch" not in text
    assert "Danach" not in text
    assert next_steps([(Hero("Rolan", "Supreme+", 25), "S", "")]) == []
