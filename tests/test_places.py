"""Das Feld liegt schräg: Die Gegner stehen oben rechts, hinten ist unten links."""

import pytest

from afkbot.invest import Hero
from afkbot.tasks import places

KINDS = {"Daimon": "Graveborn Tank", "Thador": "Wilder Tank", "Senea": "Graveborn Marksman",
         "Hugin": "Lightbearer Support", "Solise": "Wilder Support", "Silven": "Lightbearer Marksman",
         "Aurora": "Celestial Mage", "Eironn": "Wilder Rogue"}  # fmt: skip


def layout(names):
    """Der erste Name ist der stärkste."""
    steps = ["Legendary", "Epic+", "Epic", "Elite+", "Elite"]
    team = [(Hero(n, steps[i], 0), "S", f"S-Level {KINDS[n]}") for i, n in enumerate(names.split())]
    return places.layout(team)


def behind(front, back):
    return places.near((front[0] - 77, front[1] + 79), [back])


def test_field_is_symmetrical_seen_from_the_heroes():
    pairs = [(places.LEFT, places.RIGHT), (places.OUTER_L, places.OUTER_R), (places.MID_L, places.MID_R),
             (places.EDGE_L, places.EDGE_R), (places.BACK_L, places.BACK_R)]  # fmt: skip
    for left, right in pairs:
        assert places.depth(left) == pytest.approx(places.depth(right), abs=0.1)
    order = [places.TIP, places.LEFT, places.CENTER, places.MID_L, places.BACK, places.BACK_L]
    assert sorted(order, key=places.depth) == order


def test_main_team_with_hugin():
    spots = layout("Senea Daimon Hugin Aurora Silven")
    assert spots["daimon"] == places.TIP
    assert behind(spots["daimon"], spots["hugin"])
    assert behind(spots["hugin"], spots["senea"])
    assert {spots["aurora"], spots["silven"]} == {places.BACK_R, places.MID_L}


def test_second_team_with_thador():
    spots = layout("Senea Thador Daimon Solise Eironn")
    assert spots["thador"] == places.TIP
    assert behind(spots["thador"], spots["senea"])
    assert {spots["daimon"], spots["eironn"]} == {places.LEFT, places.RIGHT}
    assert spots["solise"] == places.BACK


def test_thador_and_hugin_each_help_somebody():
    spots = layout("Senea Thador Hugin Silven Eironn")
    assert behind(spots["thador"], spots["senea"])
    assert behind(spots["hugin"], spots["silven"])
    spots = layout("Senea Thador Hugin Solise Eironn")
    assert behind(spots["hugin"], spots["senea"])


@pytest.mark.parametrize("names", ["Senea Silven Aurora Hugin Solise", "Daimon Thador Eironn", "Hugin", ""])
def test_everyone_gets_a_place_of_his_own(names):
    spots = layout(names)
    assert set(spots) == set(names.lower().split())
    assert len(set(spots.values())) == len(spots)
    assert set(spots.values()) <= set(places.FIELD)


def test_walled_field_still_uses_the_usual_places():
    """In "Arena III" fängt Senea hinter der Mauer bei (203, 581) an (29.12.2026)."""
    senea = (Hero("Senea", "Epic", 0), "S", "S-Level Graveborn Marksman")
    first, second, *_ = places.choices(senea, places.CENTER, (203, 581))
    assert (first, second) == (places.CENTER, places.BACK)
    thador = (Hero("Thador", "Epic", 0), "S", "A-Level Wilder Tank")
    assert places.choices(thador, places.TIP, (203, 581)) == []
