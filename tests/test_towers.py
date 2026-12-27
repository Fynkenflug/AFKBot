"""Legend Trial mit den Texten der echten Bilder vom 26.12.2026."""

import numpy as np
import pytest
from fake_game import OVERVIEW

from afkbot.errors import BotError
from afkbot.tasks import TASKS, lineup, stages, towers
from afkbot.vision import Line, Screen

MODES = [("Battle Modes", 226, 91), ("Legend Trial", 194, 1219), ("Coming Soon", 161, 1369)]
LIST = [
    ("L egend Trial", 381, 128), ("Select a Tower", 535, 487),
    ("Tower of Light", 300, 612), ("Current Floor: 1/90", 224, 660), ("Go!", 914, 740),
    ("T ower of Natures", 302, 885), ("Current Floor: 1/90", 207, 939), ("Start Time:", 879, 996),
    ("Wed/Sat/Sun", 876, 1032), ("Not Available", 276, 1069),
    ("Tower of Eternity", 319, 1159), ("Current Floor: 1/90", 258, 1209), ("Start Time:", 929, 1289),
    ("Not Available", 323, 1336), ("Thurs/Sat/Sun", 933, 1326),
    ("Tower of Will", 301, 1448), ("Current Floor: 4/90", 223, 1502), ("Go!", 914, 1565),
]  # fmt: skip
TOWER = [("T ower ofLight", 469, 101), ("FLOOR", 531, 340), ("Locked", 694, 452), ("Challenge!", 767, 1329)]
PREP = [
    ("Tower of Light - Floor 1", 552, 65), ("Lvl. 63", 553, 195), ("Records", 297, 1828),
    ("Auto Battle", 559, 1786), ("Battle", 898, 1789),
]  # fmt: skip


@pytest.fixture
def trial(game, monkeypatch):
    """strength: so viele Stockwerke gewinnt das Team im Turm von Light und von Will."""
    game.strength = {"Light": 3, "Will": 0}
    game.teams, game.current = [], None

    def enter(name):
        game.current, game.state = name, "tower"

    def fight():
        if game.strength[game.current]:
            game.strength[game.current] -= 1
            game.state = "won"
        else:
            game.state = "defeat"

    game.add("overview", OVERVIEW, {(464, 1888): "modes"})
    game.add("modes", MODES, {(194, 1219): "list"})
    game.add("list", LIST, {(914, 740): lambda: enter("Light"), (914, 1565): lambda: enter("Will")})
    game.add("tower", TOWER, {(767, 1329): "prep"})
    game.add("prep", PREP, {(898, 1789): fight})
    game.add(
        "won",
        [("ICTORY", 613, 372), ("Victory Rewards", 534, 1218), ("Next", 750, 1793)],
        {(750, 1793): "prep"},
    )
    game.add("defeat", [("DEFEAT", 540, 300), ("Retry", 749, 1826)], {(749, 1826): "prep"})
    game.state = "overview"
    monkeypatch.setattr(lineup, "prepare_faction", lambda _bot, faction: game.teams.append(faction))
    return game


def test_only_open_towers_are_read():
    screen = Screen(np.zeros((1920, 1080, 3), np.uint8), [Line(t, x, y, x - 50) for t, x, y in LIST])
    found = towers.open_towers(screen)
    assert [(t.name, t.faction, t.floor) for t in found] == [
        ("Light", "Lightbearer", "1"),
        ("Will", "Mauler", "4"),
    ]


def test_every_open_tower_is_climbed(trial, tmp_path):
    bot = trial.bot(tmp_path, kampf={"aufstellungen": 0, "versuche": 1})
    TASKS["tuerme"][1](bot)
    assert trial.teams == ["Lightbearer", "Mauler"]
    assert bot.notes == [
        "Tower of Light: 3 Stockwerke geschafft, Start bei Stockwerk 1",
        "Tower of Will: 0 Stockwerke geschafft, Start bei Stockwerk 4",
    ]
    assert trial.state == "overview"


def test_next_may_lead_back_to_the_tower(trial, tmp_path):
    trial.screens["won"]["actions"][(750, 1793)] = "tower"
    bot = trial.bot(tmp_path, kampf={"aufstellungen": 0, "versuche": 1})
    TASKS["tuerme"][1](bot)
    assert bot.notes[0].startswith("Tower of Light: 3 ")
    assert trial.teams == ["Lightbearer", "Mauler"]  # je Turm nur einmal aufgestellt


def test_problem_in_one_tower_does_not_stop_the_others(trial, tmp_path, monkeypatch):
    def prepare(_bot, faction):
        if faction == "Lightbearer":
            raise BotError("Es ließ sich kein Held aufstellen")
        trial.teams.append(faction)

    monkeypatch.setattr(lineup, "prepare_faction", prepare)
    with pytest.raises(BotError, match="Tower of Light"):
        TASKS["tuerme"][1](trial.bot(tmp_path, kampf={"aufstellungen": 0, "versuche": 1}))
    assert trial.teams == ["Mauler"]


def test_locked_heroes_are_not_tapped(game, tmp_path):
    """Acht Helden der Fraktion sind frei, die anderen dunkel mit Schloss."""
    placed = []
    free = lineup.PORTRAITS[1:7]
    game.add("prep", PREP, {place: lambda place=place: placed.append(place) for place in lineup.PORTRAITS})
    game.state = "prep"
    plain = game.screenshot

    def screenshot():
        image = plain()
        for x, y in lineup.PORTRAITS:
            color = (
                (110, 160, 90) if (x, y) in placed else (200, 180, 190) if (x, y) in free else (70, 72, 71)
            )
            image[y - 90 : y + 90, x - 70 : x + 70] = color
        return image

    game.screenshot = screenshot
    assert lineup.fill_unlocked(game.bot(tmp_path)) == 5
    assert placed == free[:5]


def test_auto_battle_counts_all_floors(trial, tmp_path, monkeypatch):
    """Das Spiel meldete "Cleared stage x12", der Bot zählte nur 1 (26.12.2026)."""
    monkeypatch.setattr(stages, "_auto_button", lambda screen: screen.find("Auto Battle"))
    complete = [
        ("Auto Battle Complete", 527, 482),
        ("Cleared stage x12", 537, 601),
        ("Victory Rewards", 540, 943),
    ]
    trial.add("complete", [*complete, ("Tap to close", 540, 1813)], {(540, 1813): "defeat"})
    trial.screens["prep"]["actions"][(559, 1786)] = "complete"
    bot = trial.bot(tmp_path, kampf={"auto_battle": True, "bei_niederlage_aufhoeren": True})
    TASKS["tuerme"][1](bot)
    assert bot.notes[0] == "Tower of Light: 12 Stockwerke geschafft, Start bei Stockwerk 1"
    assert trial.teams == ["Lightbearer", "Mauler"]


def test_day_change_message_is_confirmed(game, tmp_path):
    game.ask("Legend Trial has been refreshed. Please enter.")
    game.bot(tmp_path).handle_popup()
    assert len(game.confirmed) == 1
