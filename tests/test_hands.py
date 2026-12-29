"""Haupthelden in der Resonating Hall tauschen."""

import json
from datetime import date

import numpy as np
import pytest
from test_heroes import Hall
from test_team import put

from afkbot.invest import Hero
from afkbot.tasks import TASKS, hands, portraits

HANDS_AT = [(136, 868), (340, 868), (540, 868), (740, 868), (944, 868)]
OTHERS_AT = [(136, 1207), (300, 1207), (462, 1207), (628, 1207)]
GOOD = ["Rowan", "Koko", "Cecia", "Thoran", "Odie"]


class World:
    """Halle mit gemalten Helden. Ziehen tauscht zwei Plätze, wie im Guide beschrieben."""

    def __init__(self, game, tmp_path, hands_, others):
        self.game, self.hands, self.others, self.works, self.drags = (
            game,
            list(hands_),
            list(others),
            True,
            [],
        )
        for name in [*hands_, *others]:
            image = np.zeros((1920, 1080, 3), np.uint8)
            put(image, name, 500, 900, 0.88)
            w, h = round(48 / 0.88), round(42 / 0.88)
            picture = hands.portraits.cv2.resize(image[900 - h : 900 + h, 500 - w : 500 + w], (96, 84))
            portraits.save(tmp_path, name, picture)
        game.add("hall", [])
        game.screens["hall"]["texts"] = self.texts
        game.state = "hall"
        plain = game.screenshot
        game.screenshot = lambda: self.paint(plain())
        game.drag = self.drag

    def texts(self):
        return [
            ("Hands of Resonance", 207, 695), ("Resonance Heroes", 193, 1054), ("Artifacts", 353, 1669),
            ("Equipment", 717, 1675), *(("Lvl.20", x, y + 90) for x, y in HANDS_AT),
            *(("Lvl.20", x, y + 77) for (x, y), _ in zip(OTHERS_AT, self.others, strict=False)),
        ]  # fmt: skip

    def paint(self, image):
        if self.game.state == "hall" and not self.game.popup:
            for name, place in zip(self.hands, HANDS_AT, strict=True):
                put(image, name, *place, 0.88)
            for name, place in zip(self.others, OTHERS_AT, strict=False):
                put(image, name, *place, 1.04)
        return image

    def drag(self, x1, y1, x2, y2, _ms):
        self.drags.append(((x1, y1), (x2, y2)))
        if self.works:
            i, j = OTHERS_AT.index((x1, y1)), HANDS_AT.index((x2, y2))
            self.others[i], self.hands[j] = self.hands[j], self.others[i]


@pytest.fixture
def world(game, tmp_path, monkeypatch):
    entries = [(Hero(name), "A", "Common Tank") for name in GOOD]
    monkeypatch.setattr(hands.formation, "own_heroes", lambda _bot, _mode: ("heute", entries))
    monkeypatch.setattr(hands.teams, "choose", lambda _mode, found, _kinds: (found[:5], "Test"))
    return lambda mine, others: World(game, tmp_path, mine, others)


def bot_for(game, tmp_path, on=True):
    return game.bot(tmp_path, helden={"haupthelden_tauschen": on, "max_levelschritte": 50})


def test_better_heroes_replace_weaker_ones(game, tmp_path, world):
    hall = world(["Rowan", "Valen", "Cecia", "Lenya", "Odie"], ["Fay", "Koko", "Thoran"])
    bot = bot_for(game, tmp_path)
    assert hands.swap(bot) == 2
    assert set(hall.hands) == set(GOOD)
    assert bot.notes == ["Neuer Hauptheld: Koko", "Neuer Hauptheld: Thoran"]


def test_nothing_is_dragged_when_the_best_are_there_or_it_is_off(game, tmp_path, world):
    hall = world(GOOD, ["Fay", "Valen"])
    assert hands.swap(bot_for(game, tmp_path)) == 0
    hall.hands[0], hall.others[0] = "Fay", "Rowan"
    assert hands.swap(bot_for(game, tmp_path, on=False)) == 0
    assert hall.drags == []


def test_failed_swap_is_not_repeated_on_the_same_day(game, tmp_path, world):
    hall = world(["Valen", "Koko", "Cecia", "Thoran", "Odie"], ["Rowan"])
    hall.works, bot = False, bot_for(game, tmp_path)
    assert hands.swap(bot) == 0
    assert "Rowan ließ sich nicht als Hauptheld einsetzen" in bot.notes[0]
    assert json.loads((tmp_path / hands.FILE).read_text())["fehlgeschlagen"] == date.today().isoformat()
    count = len(hall.drags)
    assert hands.swap(bot) == 0
    assert len(hall.drags) == count


def test_unknown_question_is_declined(game, tmp_path, world):
    hall = world(["Valen", "Koko", "Cecia", "Thoran", "Odie"], ["Rowan"])
    game.drag = lambda *_: game.ask("Swap heroes for 50 Diamonds?", icon=True)
    assert hands.swap(bot_for(game, tmp_path)) == 0
    assert game.confirmed == []
    assert "Rowan" in hall.others


def test_unknown_hand_is_only_replaced_when_all_good_heroes_are_seen():
    row = {name: (i, 868) for i, name in enumerate(GOOD[1:4])}
    hall = hands.Hall(hands={**row, "Valen": (7, 868)}, others={"Rowan": (1, 1207)}, unknown=[(9, 868)])
    assert hands.next_swap(hall, GOOD) == ("Rowan", (7, 868))
    del hall.hands["Valen"]
    hall.unknown = [(8, 868), (9, 868)]
    assert hands.next_swap(hall, GOOD) is None  # Odie fehlt, er könnte einer der Unbekannten sein
    hall.others["Odie"] = (2, 1207)
    assert hands.next_swap(hall, GOOD) == ("Rowan", (8, 868))


# ---- Zusammenspiel mit dem Leveln ----


def test_swap_comes_only_when_levelling_is_stuck(game, tmp_path, monkeypatch):
    hall, seen = Hall(game, [20, 21, 22, 22, 23], gold=3), []
    monkeypatch.setattr(hands, "swap", lambda _bot: seen.append(list(hall.levels)) or 0)
    TASKS["leveln"][1](bot_for(game, tmp_path))
    assert seen == [[23, 21, 22, 22, 23]]


def test_after_level_up_all_the_weakest_go_on_alone(game, tmp_path):
    """Plan 31: Bisher hörte der Bot auf, sobald "Level Up All" nichts mehr bewirkte."""
    hall = Hall(game, [21, 20, 22, 22, 22], gold=2)
    texts = game.screens["hall"]["texts"]
    game.screens["hall"]["texts"] = lambda: [*texts(), ("Level Up All", 540, 1560)]
    bot = bot_for(game, tmp_path)
    TASKS["leveln"][1](bot)
    assert hall.levels == [21, 22, 22, 22, 22]
    assert bot.notes == ["2 Levelschritte"]
