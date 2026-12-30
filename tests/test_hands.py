"""Haupthelden in der Resonating Hall tauschen."""

import json
from dataclasses import replace
from datetime import date

import cv2
import numpy as np
import pytest
from test_heroes import Hall
from test_team import put

from afkbot.tasks import TASKS, hands, portraits, roster

HANDS_AT = [(136, 868), (340, 868), (540, 868), (740, 868), (944, 868)]
OTHERS_AT = [(136, 1207), (300, 1207), (462, 1207), (628, 1207)]
GOOD = ["Rowan", "Koko", "Cecia", "Thoran", "Odie"]


BLUE, PURPLE = (209, 180, 144), (214, 126, 182)


class World:
    """Halle und Tauschseite mit gemalten Helden. Aufbau aus den Bildern vom 29.12.2026."""

    def __init__(self, game, tmp_path, hands_, others):
        self.game, self.hands, self.others = game, list(hands_), list(others)
        self.old = self.new = None
        self.swaps, self.works = [], True
        for name in [*hands_, *others]:
            image = np.zeros((1920, 1080, 3), np.uint8)
            put(image, name, 500, 900, 0.88)
            w, h = round(48 / 0.88), round(42 / 0.88)
            picture = cv2.resize(image[900 - h : 900 + h, 500 - w : 500 + w], (96, 84))
            portraits.save(tmp_path, name, picture)
        game.add("hall", [], {hands.CHANGE: "change"})
        game.screens["hall"]["texts"] = self.texts
        game.add("change", [("Choose the hero to be replaced", 538, 160), ("Confirm", 538, 1797)], {
            **{(x, hands.HANDS_ROW): lambda i=i: setattr(self, "old", i) for i, (x, _) in enumerate(HANDS_AT)},
            **{(127 + 165 * i, 786): lambda i=i: setattr(self, "new", i) for i in range(5)},
            (538, 1797): self.confirm,
        })  # fmt: skip
        game.state = "hall"
        plain, plain_back = game.screenshot, game.back
        game.screenshot = lambda: self.paint(plain())
        game.back = lambda: setattr(game, "state", "hall") if game.state == "change" else plain_back()

    def texts(self):
        return [
            ("Hands of Resonance", 207, 695), ("Resonance Heroes", 193, 1054), ("Artifacts", 353, 1669),
            ("Equipment", 717, 1675), *(("Lvl.20", x, y + 90) for x, y in HANDS_AT),
            *(("Lvl.20", x, y + 77) for (x, y), _ in zip(OTHERS_AT, self.others, strict=False)),
        ]  # fmt: skip

    def paint(self, image):
        if self.game.popup:
            return image
        if self.game.state == "hall":
            for name, (x, y) in zip(self.hands, HANDS_AT, strict=True):
                put(image, name, x, y, 0.88)
                image[y + 100 : y + 114, x - 80 : x + 80] = BLUE if name in roster.COMPANIONS else PURPLE
            for name, (x, y) in zip(self.others, OTHERS_AT, strict=False):
                put(image, name, x, y, 1.04)
                image[y + 82 : y + 95, x - 65 : x + 65] = BLUE if name in roster.COMPANIONS else PURPLE
        elif self.game.state == "change":
            for i, name in enumerate(self.others):
                put(image, name, 127 + 165 * i, 786)
        return image

    def confirm(self):
        i, j = self.old, self.new
        self.swaps.append((self.hands[i], self.others[j]))
        if self.works:
            self.hands[i], self.others[j] = self.others[j], self.hands[i]
        self.game.state = "hall"


RANKS = {"Rowan": "Mythic", "Koko": "Epic", "Cecia": "Epic+", "Thoran": "Legendary", "Odie": "Epic",
         "Valen": "Elite+", "Lenya": "Elite", "Fay": "Elite"}  # fmt: skip


@pytest.fixture
def world(game, tmp_path):
    heroes = [{"name": name, "aufstieg": rank, "ex": 0} for name, rank in RANKS.items()]
    (tmp_path / "helden.json").write_text(json.dumps({"gescannt": 1.0, "helden": heroes}))
    return lambda mine, others: World(game, tmp_path, mine, others)


def bot_for(game, tmp_path, on=True):
    return game.bot(tmp_path, helden={"haupthelden_tauschen": on, "max_levelschritte": 50})


def test_higher_ascended_heroes_become_main_heroes(game, tmp_path, world):
    hall = world(["Rowan", "Valen", "Cecia", "Lenya", "Odie"], ["Fay", "Koko", "Thoran"])
    bot = bot_for(game, tmp_path)
    assert hands.swap(bot) == 2
    assert set(hall.hands) == set(GOOD)
    assert bot.notes == ["Neuer Hauptheld: Thoran (Legendary)", "Neuer Hauptheld: Koko (Epic)"]


def test_nothing_is_swapped_when_the_best_are_there_or_it_is_off(game, tmp_path, world):
    hall = world(GOOD, ["Fay", "Valen"])
    assert hands.swap(bot_for(game, tmp_path)) == 0
    hall.hands[0], hall.others[0] = "Fay", "Rowan"
    assert hands.swap(bot_for(game, tmp_path, on=False)) == 0
    assert hall.swaps == []


def test_failed_swap_is_not_repeated_on_the_same_day(game, tmp_path, world):
    hall = world(["Valen", "Koko", "Cecia", "Thoran", "Odie"], ["Rowan"])
    hall.works, bot = False, bot_for(game, tmp_path)
    assert hands.swap(bot) == 0
    assert "Rowan ließ sich nicht als Hauptheld einsetzen" in bot.notes[0]
    assert json.loads((tmp_path / hands.FILE).read_text())["fehlgeschlagen"] == date.today().isoformat()
    count = len(hall.swaps)
    assert hands.swap(bot) == 0
    assert len(hall.swaps) == count


def test_companions_are_replaced_first(game, tmp_path, world):
    """Chippy und Hammie können nicht aufsteigen. Auch ein Held auf Elite ist besser."""
    hall = world(["Rowan", "Hammie", "Chippy", "Cecia", "Odie"], ["Koko", "Lenya"])
    assert hands.swap(bot_for(game, tmp_path)) == 2
    assert hall.swaps == [("Hammie", "Koko"), ("Chippy", "Lenya")]
    assert set(hall.others) == {"Hammie", "Chippy"}


def test_unknown_question_is_declined(game, tmp_path, world):
    hall = world(["Valen", "Koko", "Cecia", "Thoran", "Odie"], ["Rowan"])
    game.screens["change"]["actions"][(538, 1797)] = lambda: game.ask("Swap for 50 Diamonds?", icon=True)
    assert hands.swap(bot_for(game, tmp_path)) == 0
    assert game.confirmed == []
    assert game.state == "hall"
    assert "Rowan" in hall.others


def test_only_a_higher_rank_counts():
    place = {name: (i, 868) for i, name in enumerate(GOOD)}
    ranks = dict.fromkeys([*GOOD, "Fay"], 3)
    assert hands.next_swap(hands.Hall(place, {"Fay": (1, 1207)}), ranks) is None  # gleich weit
    ranks["Fay"] = 4
    ranks["Koko"] = 2
    assert hands.next_swap(hands.Hall(place, {"Fay": (1, 1207)}), ranks) == ("Fay", place["Koko"])


def test_better_one_comes_first_if_both_are_equally_far():
    place = {name: (i, 868) for i, name in enumerate(GOOD[:4])}
    hall = hands.Hall(place, {"Fay": (1, 1207), "Bonnie": (2, 1207)}, [], [(9, 868)])
    ranks = dict.fromkeys([*GOOD, "Fay", "Bonnie"], 3)
    assert hands.next_swap(hall, ranks, {"Fay": -90, "Bonnie": -40})[0] == "Bonnie"


def test_levels_read_as_one_line_do_not_hide_heroes(game, tmp_path, world):
    """30.12.2026: "Lvl. 60+Lvl. 60" galt als ein Held, Rowan blieb draußen und Elite-Helden kamen hinein."""
    hall = world(["Valen", "Koko", "Cecia", "Thoran", "Odie"], ["Fay", "Rowan", "Lenya"])
    plain = hall.texts

    def merged():
        kept = [t for t in plain() if t[2] != OTHERS_AT[0][1] + 77]
        return [*kept, ("Lvl. 60+Lvl. 60+ Lvl. 60", 308, OTHERS_AT[0][1] + 77)]

    game.screens["hall"]["texts"] = merged
    read = game.read
    game.read = lambda image: [replace(ln, left=68) if ln.text.count("Lvl") > 1 else ln for ln in read(image)]
    assert hands.swap(bot_for(game, tmp_path)) == 1
    assert hall.swaps == [("Valen", "Rowan")]


def test_heroes_with_unknown_rank_stay():
    hall = hands.Hall({"Rowan": (0, 868)}, {"Fay": (1, 1207)}, [(i, 868) for i in range(1, 5)])
    assert hands.next_swap(hall, {"Fay": 9}) is None
    assert hands.next_swap(hall, {"Fay": 9, "Rowan": 1}) == ("Fay", (0, 868))


def test_without_a_scan_nothing_is_swapped(game, tmp_path, world):
    hall = world(["Valen", "Koko", "Cecia", "Thoran", "Odie"], ["Rowan"])
    (tmp_path / "helden.json").unlink()
    assert hands.swap(bot_for(game, tmp_path)) == 0
    assert hall.swaps == []


# ---- Zusammenspiel mit dem Leveln ----


def test_best_heroes_are_chosen_before_levelling(game, tmp_path, monkeypatch):
    hall, seen = Hall(game, [20, 21, 22, 22, 23], gold=3), []
    monkeypatch.setattr(hands, "swap", lambda _bot: seen.append(list(hall.levels)) or 0)
    TASKS["leveln"][1](bot_for(game, tmp_path))
    assert seen == [[20, 21, 22, 22, 23]]


def test_after_level_up_all_the_weakest_go_on_alone(game, tmp_path):
    """Plan 31: Bisher hörte der Bot auf, sobald "Level Up All" nichts mehr bewirkte."""
    hall = Hall(game, [21, 20, 22, 22, 22], gold=2)
    texts = game.screens["hall"]["texts"]
    game.screens["hall"]["texts"] = lambda: [*texts(), ("Level Up All", 540, 1560)]
    bot = bot_for(game, tmp_path)
    TASKS["leveln"][1](bot)
    assert hall.levels == [21, 22, 22, 22, 22]
    assert bot.notes == ["2 Levelschritte"]
