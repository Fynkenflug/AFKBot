"""Kämpfe, in denen nur wenige Helden erlaubt sind, wie "Solo Crucible" (25.12.2026)."""

import cv2
import numpy as np
import pytest

from afkbot.errors import BotError
from afkbot.tasks import lineup, story
from afkbot.vision import Screen

BEIGE, GRAY, GREEN = (201, 215, 220), (131, 114, 124), (113, 140, 53)


def draw_slots(image, placed, allowed):
    """Der Reiter über der Heldenliste, gemessen an zwei echten Bildern."""
    image[1145:1156] = BEIGE
    half = 29 + 19 * (allowed - 1)
    image[1110:1146, 540 - half : 540 + half] = BEIGE
    for i in range(allowed):
        x = 540 + 38 * i - 19 * (allowed - 1)
        color = GREEN if i < placed else GRAY
        cv2.circle(image, (x, 1128), 9, color, -1)
        cv2.rectangle(image, (x - 15, 1138), (x + 15, 1150), color, -1)
        cv2.rectangle(image, (x - 5, 1134), (x + 5, 1142), color, -1)


@pytest.mark.parametrize("state", [(0, 1), (1, 1), (1, 3), (4, 5)])
def test_figures_show_how_many_heroes_may_fight(state):
    image = np.full((1920, 1080, 3), 90, np.uint8)
    assert lineup.slots(Screen(image)) is None
    draw_slots(image, *state)
    assert lineup.slots(Screen(image)) == state
    assert lineup.few_slots(Screen(image)) is (state[1] < 5)


@pytest.fixture
def solo(game):
    """Eine Aufstellung für einen Helden. works: Plätze in der Liste, die sich antippen lassen."""
    game.placed, game.works = [], set(lineup.PORTRAITS)
    game.allowed = 1

    def tap(place):
        if place in game.works and len(game.placed) < game.allowed:
            game.placed.append(place)

    actions = {place: lambda place=place: tap(place) for place in lineup.PORTRAITS}
    game.add("solo", [("-Solo Crucible", 545, 113), ("Battle", 633, 1789)], actions)
    game.state = "solo"
    plain = game.screenshot

    def screenshot():
        image = plain()
        draw_slots(image, len(game.placed), game.allowed)
        for x, y in game.placed:
            image[y - 90 : y + 90, x - 65 : x + 65] = (110, 160, 90)
        return image

    game.screenshot = screenshot
    return game


def test_only_one_hero_is_placed(solo, tmp_path):
    """Der Bot wollte fünf Helden aufstellen und hing fest."""
    bot = solo.bot(tmp_path)
    story.need_full_team(bot, bot.look())
    assert solo.placed == [lineup.PORTRAITS[0]]
    taps = len(solo.taps)
    story.need_full_team(bot, bot.look())  # steht schon einer, tippt er nichts mehr an
    assert len(solo.taps) == taps


def test_next_hero_is_tried_and_failure_is_reported(solo, tmp_path):
    solo.works = {lineup.PORTRAITS[1]}
    bot = solo.bot(tmp_path)
    lineup.fill_slots(bot)
    assert solo.placed == [lineup.PORTRAITS[1]]
    solo.placed, solo.works = [], set()
    bot.sleep(1)
    with pytest.raises(BotError):
        lineup.fill_slots(bot)


def test_hero_from_the_ranking_comes_first(solo, tmp_path, monkeypatch):
    chosen = lineup.PORTRAITS[4]
    first = lineup.PORTRAITS[0]
    monkeypatch.setattr(lineup, "_slot_choices", lambda _bot: iter([("Senea", chosen), ("Hugin", first)]))
    lineup.fill_slots(solo.bot(tmp_path))
    assert solo.placed == [chosen]


def test_quick_fill_taps_the_first_free_heroes(game, tmp_path):
    """Auf dem Feld von "Crystal Defense" scheiterte das genaue Aufstellen vierzehnmal (27.12.2026)."""
    placed = {lineup.PORTRAITS[1]}
    game.add("field", [("Battle", 723, 1789)])
    game.state = "field"
    plain = game.screenshot

    def screenshot():
        image = plain()
        for x, y in placed:
            image[y - 95 : y + 95, x - 68 : x + 68] = (60, 180, 90)
        return image

    game.screenshot, game.tap = screenshot, lambda x, y: placed.add((x, y))
    assert lineup.quick_fill(game.bot(tmp_path)) == lineup.TEAM_SIZE
    assert placed == set(lineup.PORTRAITS[:5])
