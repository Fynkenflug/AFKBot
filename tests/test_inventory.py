"""Inventar. Texte und Plätze aus den echten Bildern vom 30.12.2026."""

import cv2
import pytest

from afkbot.tasks import TASKS, inventory
from afkbot.vision import Line

BLUE, PURPLE = (150, 110, 60), (150, 50, 110)
DOT = (815, 407)


class Bag:
    def __init__(self, game):
        self.game, self.stones, self.recycled, self.used, self.tile = game, 60, 0, 0, BLUE
        self.text = "Collect and use 60 Soulstones (A-Level) to get 1 random"
        game.screens["menu"]["texts"].append(("Inventory", 300, 1250))
        game.screens["menu"]["actions"][(300, 1250)] = "bag"
        game.add("bag", [("I", 222, 172), ("nventory", 488, 198), ("Quick Recycle", 879, 1667), ("All", 430, 1795)],
                 {(879, 1667): "recycle", (742, 517): "stone"})  # fmt: skip
        game.add("recycle", [("Recycle", 162, 786), ("Recycle low-level equipment to get forging", 773, 768),
                             ("Rewards", 173, 1271), ("1375", 186, 1482), ("Recycle", 540, 1604)],
                 {(540, 1604): self.recycle})  # fmt: skip
        game.add("stone", [], {(633, 1801): self.use})
        game.screens["stone"]["texts"] = lambda: [
            ("Soulstone (A Level)", 368, 968), (f"Owned:{self.stones}", 360, 1041), (self.text, 511, 1202),
            ("Use", 633, 1801)]  # fmt: skip
        game.add("reward", [("Tap to close", 540, 1800)], {(540, 1800): "bag"})
        plain, leave = game.screenshot, game.back
        game.screenshot = lambda: self.paint(plain())
        game.back = lambda: (
            setattr(game, "state", "bag") if game.state in ("recycle", "stone", "reward") else leave()
        )

    def paint(self, image):
        if self.game.state == "bag" and self.stones:
            cv2.circle(image, DOT, 12, (30, 150, 255), -1)
        if self.game.state == "recycle":
            image[1000:1024, 240:400] = BLUE
            image[1000:1024, 105:240] = self.tile
        return image

    def recycle(self):
        self.recycled += 1
        self.game.state = "reward"

    def use(self):
        self.used += 1
        self.stones -= 60
        self.game.state = "reward"


@pytest.fixture
def bag(game):
    return Bag(game)


def run(bag, tmp_path, **config):
    bot = bag.game.bot(tmp_path, inventar=config)
    TASKS["inventar"][1](bot)
    assert bag.game.state == "overview"
    return bot.notes


def test_recycles_and_uses_soulstones(bag, tmp_path):
    assert run(bag, tmp_path) == [
        "Alte Ausrüstung eingeschmolzen, 1375 Schmiedematerial",
        "1 Mal Seelensteine eingelöst",
    ]
    assert (bag.recycled, bag.used) == (1, 1)


def test_never_recycles_purple_equipment(bag, tmp_path):
    bag.tile = PURPLE
    assert "Wertvolleres" in run(bag, tmp_path)[0]
    assert bag.recycled == 0


def test_recycling_can_be_turned_off(bag, tmp_path):
    run(bag, tmp_path, einschmelzen=False)
    assert (bag.recycled, bag.used) == (0, 1)


def test_unknown_question_about_recycling_is_declined(bag, tmp_path):
    bag.game.screens["recycle"]["actions"][(540, 1604)] = lambda: bag.game.ask("Something new?")
    assert "abgelehnt" in run(bag, tmp_path)[0]
    assert bag.game.confirmed == []


@pytest.mark.parametrize(
    ("stones", "text"),
    [
        (59, "Collect and use 60 Soulstones (A-Level) to get 1 random"),
        (60, "Use 60 Soulstones to choose 1 hero, not random"),
        (60, "Opens a chest"),
    ],
)
def test_other_items_are_left_alone(bag, tmp_path, stones, text):
    bag.stones, bag.text = stones, text
    run(bag, tmp_path)
    assert bag.used == 0


def test_nothing_to_recycle(bag, tmp_path):
    bag.stones = 0
    bag.game.screens["recycle"]["texts"] = [t for t in bag.game.screens["recycle"]["texts"] if t[0] != "1375"]
    assert run(bag, tmp_path) == []
    assert bag.recycled == 0
    assert list((tmp_path / "debug").glob("*_einschmelzen_nichts.png"))


def test_small_amount_is_read_from_the_crop(bag, tmp_path):
    """Auf dem ganzen Bild fehlte die Zahl am 01.01.2027 vermutlich, dann schmolz er nichts ein."""
    texts, full = bag.game.screens["recycle"]["texts"], bag.game.read
    bag.game.screens["recycle"]["texts"] = [t for t in texts if t[0] != "1375"]
    bag.game.read = lambda image: full(image) if image.shape[:2] == (1920, 1080) else [Line("x25", 250, 120)]
    assert "Alte Ausrüstung eingeschmolzen, x25 Schmiedematerial" in run(bag, tmp_path)
    assert bag.recycled == 1


def test_dots_are_found():
    import numpy as np

    from afkbot.vision import Screen

    image = np.full((1920, 1080, 3), 230, np.uint8)
    cv2.circle(image, DOT, 12, (30, 150, 255), -1)
    assert inventory.usable_items(Screen(image)) == [(743, 517)]
