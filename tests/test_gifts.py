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


# ---- Reiterleiste und begrenzte Angebote, Bilder vom 29.12.2026 ----


class Strip:
    """Noble Path: Der gewählte Reiter rückt in die Mitte, es sind immer drei zu sehen."""

    def __init__(self, world, tabs, gifts_in):
        self.world, self.tabs, self.open, self.first = world, tabs, 0, 0
        self.gifts, self.claimed = set(gifts_in), []
        world.marks["overview"] = [(1048, 1299, True)]
        world.screens["overview"]["actions"] |= {(1011, 1329): "pass"}
        world.add("pass", [])
        world.screens["pass"]["texts"] = self.texts
        plain = world.tap
        world.tap = lambda x, y: self.tap(x, y) if world.state == "pass" else plain(x, y)
        world.swipe = self.swipe
        self.mark()

    def shown(self):
        return [(name, 343 + 270 * i) for i, name in enumerate(self.tabs[self.first : self.first + 3])]

    def mark(self):
        marks = [(x + 100, 1743, True) for name, x in self.shown() if name in self.gifts]
        if self.tabs[self.open] in self.gifts:
            marks.append((482, 434, True))
        self.world.marks["pass"] = marks

    def texts(self):
        name = self.tabs[self.open]
        claim = [("Quick Claim", 837, 1646)] if name in self.gifts else []
        return [(name, 300, 80), ("Unlock Secret Trek", 887, 350), ("+", 622, 364), *claim,
                *((tab, x, 1848) for tab, x in self.shown())]  # fmt: skip

    def tap(self, x, y):
        self.world.taps.append(("pass", x, y))
        assert not (x > 580 and 300 < y < 400), "Beim Kaufknopf getippt!"
        if abs(x - 837) < 200 and abs(y - 1646) < 40 and self.tabs[self.open] in self.gifts:
            self.gifts.remove(self.tabs[self.open])
            self.claimed.append(self.tabs[self.open])
        for name, place in self.shown():
            if abs(x - place) < 110 and y > 1730:
                self.open = self.tabs.index(name)
                self.first = max(0, min(self.open - 1, len(self.tabs) - 3))
        self.mark()

    def swipe(self, x1, _y1, x2, _y2, _ms):
        step = 1 if x1 > x2 else -1
        self.first = max(0, min(self.first + step, len(self.tabs) - 3))
        self.mark()


@pytest.mark.parametrize(
    ("tabs", "gifts_in"),
    [
        (["Noble Path", "Journey Chronicle", "Winter Journal", "Fabled Road"],
         ["Noble Path", "Winter Journal", "Fabled Road"]),
        (["Noble Path", "A", "B", "C", "D", "E", "Letzter"], ["Letzter"]),
        (["Noble Path", "A", "B"], ["A", "B"]),
    ],
)  # fmt: skip
def test_every_tab_of_the_strip_is_claimed(world, tmp_path, tabs, gifts_in):
    strip = Strip(world, tabs, gifts_in)
    run(world, tmp_path)
    assert sorted(strip.claimed) == sorted(gifts_in)


class Offers:
    """Drei Seiten Angebote. free: Seite -> so viele kostenlose Felder hintereinander."""

    def __init__(self, world, free, start=0):
        self.world, self.free, self.page, self.taken = world, dict(free), start, []
        world.screens["overview"]["texts"] += [("22:59:48", 78, 554)]
        world.screens["overview"]["actions"][(78, 499)] = "offers"
        world.add("offers", [("Special Limited Bundle", 537, 686), ("Concludes in 70:57:33", 534, 756),
                             ("20", 794, 1266), ("Tap to exit", 539, 1814)],
                  {(52, 960): lambda: self.turn(-1), (1028, 960): lambda: self.turn(1),
                   (347, 990): self.take, (794, 1266): lambda: pytest.fail("Gekauft!")})  # fmt: skip
        world.add(
            "reward", [("Rewards Obtained", 540, 650), ("Tap to close", 540, 1812)], {(540, 1812): "offers"}
        )
        plain, full = world.screenshot, world.read

        def screenshot():
            image = plain()
            if world.state == "offers":
                image[:] = 40
                if self.page > 0:
                    cv2.rectangle(image, (45, 930), (58, 990), (255, 255, 255), -1)
                if self.page < 2:
                    cv2.rectangle(image, (1022, 930), (1035, 990), (255, 255, 255), -1)
                if self.free.get(self.page):
                    image[806:1038, 175:520] = (90, 220, 250)
            return image

        def read(image):
            if world.state == "offers" and image.shape[:2] != (1920, 1080):
                return [Line("Free", 344, 370)]
            return full(image)

        world.screenshot, world.read = screenshot, read

    def turn(self, step):
        assert 0 <= self.page + step <= 2, "Neben die Pfeile getippt, das Fenster wäre zu"
        self.page += step

    def take(self):
        assert self.free.get(self.page)
        self.free[self.page] -= 1
        self.taken.append(self.page)
        self.world.state = "reward"


@pytest.mark.parametrize("start", [0, 1, 2])
def test_free_fields_on_all_offer_pages_are_taken(world, tmp_path, start):
    offers = Offers(world, {0: 1, 2: 1}, start)
    notes = run(world, tmp_path)
    assert offers.taken == [0, 2]
    assert notes[0] == "2 Mal etwas Kostenloses in den begrenzten Angeboten abgeholt"
    assert world.state == "overview"


def test_offers_without_anything_free_are_only_looked_at(world, tmp_path):
    offers = Offers(world, {})
    assert run(world, tmp_path) == ["Keine Geschenke in der Hauptansicht"]
    assert offers.taken == []
    assert {t[1:] for t in world.taps if t[0] == "offers"} <= {(52, 960), (1028, 960), (539, 1814)}


def test_all_heroes_with_gifts_in_one_visit(world, tmp_path):
    """Am 30.12.2026 ging der Bot nach jedem Helden zur Hauptansicht zurück."""
    world.marks = {
        "overview": [(666, 1792, True)],
        "hall": [(215, 754, True), (416, 754, True), (1048, 754, False)],
    }
    world.screens["overview"]["actions"][(629, 1822)] = "hall"
    world.add("hall", [("Artifacts", 353, 1669), ("Equipment", 717, 1675)])
    opened = []

    def hero(x):
        def open_():
            opened.append(x)
            world.state = f"hero{x}"

        return open_

    for x in (178, 379):

        def claim(x=x):
            world.marks["hall"].remove((x + 37, 754, True))
            world.add(f"hero{x}", [("Done", 540, 1700)])
            if len(world.marks["hall"]) == 1:
                world.marks["overview"] = []

        world.screens["hall"]["actions"][(x, 784)] = hero(x)
        world.add(f"hero{x}", [("Claim", 540, 1700)], {(540, 1700): claim})
    plain_back = world.back
    world.back = lambda: setattr(world, "state", "hall") if world.state.startswith("hero") else plain_back()
    assert run(world, tmp_path) == ["1 Geschenke gefunden, 2 Mal abgeholt"]
    assert opened == [178, 379]
    assert len([t for t in world.taps if t[0] == "overview"]) == 1


def test_gift_on_an_orange_hero_card():
    image = np.full((1920, 1080, 3), (50, 130, 220), np.uint8)
    shape = gifts._bits(gifts.HERO_GIFT, gifts.HERO_GIFT_WIDTH) > 0
    image[1095 : 1095 + shape.shape[0], 184 : 184 + shape.shape[1]][shape] = (170, 240, 255)
    assert gifts.hero_gifts(Screen(image)) == [(202, 1113)]
