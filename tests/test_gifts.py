import cv2
import numpy as np
import pytest

from afkbot.tasks import TASKS, gifts
from afkbot.vision import Line, Screen

ORANGE, PALE = (50, 115, 255), (170, 240, 255)


def badge(image, x, y, gift=True):
    cv2.circle(image, (x, y), 19, ORANGE, -1)
    if gift:
        cv2.rectangle(image, (x - 13, y - 6), (x + 13, y), PALE, -1)
        cv2.rectangle(image, (x - 11, y + 2), (x + 11, y + 12), PALE, -1)
    else:
        cv2.line(image, (x, y - 12), (x, y + 4), PALE, 4)
        cv2.circle(image, (x, y + 11), 2, PALE, -1)


@pytest.fixture
def world(game):
    """marks: Bildschirm -> Schilder als (x, y, Geschenk?)."""
    game.marks = {}
    plain = game.screenshot

    def screenshot():
        image = plain()
        if not game.popup:
            for mark in game.marks.get(game.state, ()):
                badge(image, *mark)
        return image

    game.screenshot = screenshot
    return game


def run(game, tmp_path):
    bot = game.bot(tmp_path)
    TASKS["geschenke"][1](bot)
    return bot.notes


def test_gift_and_exclamation_mark_are_told_apart():
    image = np.zeros((1920, 1080, 3), np.uint8)
    badge(image, 1048, 1299)
    badge(image, 1048, 1446, gift=False)
    badge(image, 90, 1604)
    assert gifts.gift_badges(Screen(image)) == [(1048, 1299), (90, 1604)]


def test_every_gift_is_opened_and_claimed(world, tmp_path):
    world.marks["overview"] = [(1048, 1299, True), (1048, 1446, False), (90, 1604, True)]
    world.screens["overview"]["actions"] |= {(1011, 1329): "cards", (53, 1634): "compass"}
    world.add("cards", [("Claim", 800, 900)], {(800, 900): lambda: world.add("cards", [("Done", 800, 900)])})
    world.add("compass", [("Exploration", 540, 200)])
    world.marks["compass"] = [(500, 400, True)]
    world.screens["compass"]["actions"] = {(463, 430): "tab"}
    world.add(
        "tab", [("Claim All", 540, 1700)], {(540, 1700): lambda: world.add("tab", [("Done", 540, 1700)])}
    )
    assert run(world, tmp_path) == ["2 Geschenke gefunden, 2 Mal abgeholt"]
    assert not [t for t in world.taps if t[0] == "overview" and abs(t[2] - 1476) < 20]
    assert world.state == "overview"


def test_nothing_is_bought(world, tmp_path):
    world.marks["overview"] = [(1048, 1299, True)]
    world.screens["overview"]["actions"] |= {(1011, 1329): "offer"}
    world.add("offer", [("Special Pack", 540, 300), ("€ 4,99", 540, 1500), ("Claim", 540, 1600)])
    assert run(world, tmp_path) == ["1 Geschenke gefunden, 0 Mal abgeholt"]
    assert [t for t in world.taps if t[0] == "offer"] == []
    assert list((tmp_path / "debug").glob("*geschenk_offen.png"))


def test_question_with_a_price_is_declined(world, tmp_path):
    world.marks["overview"] = [(1048, 1299, True)]
    world.screens["overview"]["actions"] |= {(1011, 1329): "cards"}
    world.add("cards", [("Claim", 800, 900)], {(800, 900): lambda: world.ask("Use 50 Diamonds?", icon=True)})
    run(world, tmp_path)
    assert world.confirmed == []


def test_without_gifts_nothing_is_tapped(world, tmp_path):
    world.marks["overview"] = [(1048, 1446, False)]
    assert run(world, tmp_path) == ["Keine Geschenke in der Hauptansicht"]
    assert world.taps == []


def test_afk_progress_is_left_to_the_other_task(world, tmp_path):
    world.marks["overview"] = [(154, 1778, True)]
    assert run(world, tmp_path) == ["Keine Geschenke in der Hauptansicht"]
    assert world.taps == []


def test_badge_on_the_left_edge(world, tmp_path):
    world.marks["overview"] = [(36, 472, True)]
    world.screens["overview"]["actions"] |= {(75, 517): "bag"}
    world.add("bag", [("Claim", 540, 1600)], {(540, 1600): lambda: world.add("bag", [("Done", 540, 1600)])})
    assert run(world, tmp_path) == ["1 Geschenke gefunden, 1 Mal abgeholt"]


GLOW, LOCKED, SOLD = (75, 215, 251), (255, 255, 255), (110, 110, 110)


def test_shining_free_fields_are_taken_but_nothing_with_a_price(world, tmp_path):
    """Angebot vom 28.12.2026: Erst leuchtet "Free", danach etwas für 20 Bernstein. Das kostet Geld."""
    world.marks["overview"] = [(1048, 1299, True)]
    fields = [("Free", 348, 992), ("Free", 770, 992), ("20", 770, 1266), ("Free", 348, 1266)]
    done = []

    def take():
        done.append(len(done))
        world.state = "reward"

    actions = {(x, y): take for _text, x, y in fields}
    world.screens["overview"]["actions"] |= {(1011, 1329): "offer"}
    world.add("offer", [*fields, ("Tap to exit", 540, 1812)], actions)
    world.add("reward", [("Rewards Obtained", 540, 650), ("Tap to close", 540, 1812)], {(540, 1812): "offer"})
    plain = world.screenshot

    def screenshot():
        image = plain()
        if world.state == "offer":
            for i, (_text, x, y) in enumerate(fields):
                color = SOLD if i < len(done) else GLOW if i == len(done) else LOCKED
                cv2.rectangle(image, (x - 170, y - 180), (x + 170, y - 40), color, -1)
        return image

    world.screenshot = screenshot
    assert run(world, tmp_path) == ["1 Geschenke gefunden, 2 Mal abgeholt"]
    assert len(done) == 2
    assert not [t for t in world.taps if t[0] == "offer" and t[1:] == (770, 1266)]


def test_reached_points_of_an_event():
    """Texte aus "Dreamdelve" vom 27.12.2026: 180 Punkte, die Belohnung bei 120 ist schon abgeholt."""
    image = np.full((1920, 1080, 3), 200, np.uint8)
    image[500:585, 162:222] = (120, 160, 90)
    texts = [("Dreamdelve", 250, 97), ("180", 79, 631), ("120", 192, 638), ("140", 299, 636), ("180", 510, 639),
             ("200", 616, 638), ("40", 272, 787)]  # fmt: skip
    screen = Screen(image, [Line(t, x, y, x - 30) for t, x, y in texts])
    assert gifts.event_points(screen) == [(299, 541), (510, 544)]


def test_next_day_in_journeys_gift():
    image = np.zeros((1920, 1080, 3), np.uint8)
    texts = [("Journey's Gift", 440, 130), ("Day", 140, 1341), ("6", 140, 1395), ("Day", 136, 1524)]
    screen = Screen(image, [Line(t, x, y, x - 30) for t, x, y in texts])
    assert gifts.next_day(screen) == [(230, 1386)]


# ---- Erster langer Lauf bei Fynkenflug, 29.12.2026 ----


def draw_shape(image, x, y):
    """Schild mit Paket nach der echten Form."""
    rows = [f"{int(r, 16):0{gifts.GIFT_WIDTH}b}" for r in gifts.GIFT_SHAPE.split()]
    for dy, row in enumerate(rows):
        for dx, bit in enumerate(row):
            image[y - len(rows) // 2 + dy, x - gifts.GIFT_WIDTH // 2 + dx] = ORANGE if bit == "1" else PALE


def test_gift_on_orange_ground_is_found():
    image = np.zeros((1920, 1080, 3), np.uint8)
    image[660:860, 40:345] = ORANGE  # das Bild von "Journey's Gift" verschmilzt mit dem Schild
    draw_shape(image, 347, 669)
    assert gifts.gift_badges(Screen(image)) == [(347, 669)]


SHOP = [("17,99 €", 357, 361), ("Purchase", 100, 1020), ("Free Newbie Bundle", 858, 654), ("Free", 854, 844),
        ("Elite Mauler Bundle", 858, 955), ("20", 885, 1139)]  # fmt: skip


@pytest.mark.parametrize("title", ["Rewards Obtained", "Successfully Purchased"])
def test_free_bundle_is_taken_next_to_a_shop_tab(world, tmp_path, title):
    world.marks["overview"] = [(1048, 1299, True)]
    world.marks["shop"] = [(1007, 621, True)]
    world.screens["overview"]["actions"] |= {(1011, 1329): "shop"}

    def take():
        world.marks["shop"] = []
        world.add("shop", [*SHOP, (title, 540, 700), ("Tap to close", 540, 1812)],
                  {(540, 1812): lambda: world.add("shop", SHOP)})  # fmt: skip

    world.add("shop", SHOP, {(854, 844): take})
    assert run(world, tmp_path) == ["1 Geschenke gefunden, 1 Mal abgeholt"]
    assert {t[1:] for t in world.taps if t[0] == "shop"} == {(854, 844), (540, 1812)}


def test_free_without_a_gift_badge_stays_untouched(world, tmp_path):
    world.marks["overview"] = [(1048, 1299, True)]
    world.screens["overview"]["actions"] |= {(1011, 1329): "shop"}
    world.add("shop", SHOP)
    run(world, tmp_path)
    assert [t for t in world.taps if t[0] == "shop"] == []


def test_heroes_for_logging_in_are_taken(world, tmp_path):
    world.marks["overview"] = [(1048, 1299, True)]
    world.screens["overview"]["actions"] |= {(1011, 1329): "login"}
    title, left = ("Get Free Heroes", 433, 173), [101, 250]

    def page():
        world.add("login", [title, *(("Obtainable", x, 1107) for x in left), ("3", 394, 1107)],
                  {(x, 1217): take(x) for x in left})  # fmt: skip

    def take(x):
        def action():
            left.remove(x)
            page()
            world.add("hero", [("Valen", 540, 900), ("Tap to continue", 540, 1800)], {(540, 1800): "login"})
            world.state = "hero"

        return action

    page()
    assert run(world, tmp_path) == ["1 Geschenke gefunden, 2 Mal abgeholt"]
    assert left == []
