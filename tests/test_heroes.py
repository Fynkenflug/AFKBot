import cv2
import numpy as np
import pytest

from afkbot.tasks import TASKS
from afkbot.tasks import heroes as heroes_task
from afkbot.vision import Line, Screen


class Hall:
    """Resonating Hall eines neuen Kontos ohne "Level Up All". Texte vom 22. und 23.12.2026."""

    def __init__(self, game, levels, gold, cap=99):
        self.game, self.levels, self.gold, self.cap, self.open = game, list(levels), gold, cap, None
        game.screens["overview"]["actions"][(620, 1830)] = "hall"
        spots = (159, 341, 564, 766, 944)
        game.add("hall", [], {(x, 868): lambda i=i: self.show(i) for i, x in enumerate(spots)})
        game.screens["hall"]["texts"] = lambda: [
            ("Resonating Hall", 259, 66), ("Resonance Level: 20", 530, 638), ("Hands of Resonance", 207, 695),
            *((f"+Lvl. {level}", x, 958) for level, x in zip(self.levels, spots, strict=True)),
            ("Resonance Heroes", 193, 1054), ("Lvl.20", 152, 1284), ("Artifacts", 353, 1669),
            ("Equipment", 717, 1675),
        ]  # fmt: skip
        ascend = lambda: pytest.fail("Ascend angetippt")  # noqa: E731
        game.add("hero", [], {(778, 1767): self.level_up, (409, 1781): ascend})
        game.screens["hero"]["texts"] = self.hero
        shot = game.screenshot
        game.screenshot = lambda: self.paint(shot())
        plain = game.back
        game.back = lambda: setattr(game, "state", "hall") if game.state == "hero" else plain()

    def paint(self, image):
        """Der Knopf "Level Up" ist grün, ohne Rohstoffe grau. Farben aus dem echten Spiel."""
        if self.game.state in ("hero", "upgrade"):
            image = image.copy()
            color = (92, 157, 103) if self.gold else (150, 150, 150)
            cv2.rectangle(image, (430, 1725), (1050, 1860), color, -1)
        return image

    def show(self, index):
        self.open, self.game.state = index, "hero"

    def hero(self):
        level = self.levels[self.open]
        button = "Level Up" if level < self.cap else "No Need to Level Up"
        return [("Cecia", 264, 109), ("Level", 789, 1499), (str(900 + level), 889, 1585), ("Ascend", 409, 1781),
                (button, 778, 1767), ("0/1", 401, 1833), (f"{self.gold}K/580", 716, 1833)]  # fmt: skip

    def level_up(self):
        if self.gold and self.levels[self.open] < self.cap:
            self.gold -= 1
            self.levels[self.open] += 1


def run(game, tmp_path, steps=150):
    bot = game.bot(tmp_path, helden={"max_levelschritte": steps})
    TASKS["leveln"][1](bot)
    return bot.notes


def test_main_heroes_are_levelled_evenly_until_nothing_is_left(game, tmp_path):
    hall = Hall(game, [22, 21, 20, 20, 20], gold=27)
    assert run(game, tmp_path) == ["27 Levelschritte"]
    assert hall.gold == 0
    assert min(hall.levels) >= 22
    assert max(hall.levels) - min(hall.levels) <= 10


def test_hero_is_not_left_in_between(game, tmp_path):
    """Der Bot ging nach fünf Leveln hinaus und gleich wieder in denselben Helden (28.12.2026)."""
    hall = Hall(game, [101, 110, 110, 110, 110], gold=9, cap=120)
    visits, show = [], hall.show
    hall.show = lambda index: (visits.append(index), show(index))
    run(game, tmp_path)
    assert hall.levels[0] == 110
    assert visits.count(0) == 1


def test_level_that_cannot_be_right_is_read_again(game, tmp_path):
    """Aus 106 wurde beim Lesen eine 1 (28.12.2026)."""
    hall = Hall(game, [106, 110, 110, 110, 110], gold=0, cap=120)
    texts, wrong = game.screens["hall"]["texts"], [1]
    game.screens["hall"]["texts"] = lambda: [
        ("+Lvl. 1", x, y) if text == "+Lvl. 106" and wrong and not wrong.clear() else (text, x, y)
        for text, x, y in texts()
    ]
    game.state = "hall"
    assert heroes_task._read_main_heroes(game.bot(tmp_path))[0][0] == hall.levels[0]


def test_stops_at_the_highest_level(game, tmp_path):
    hall = Hall(game, [48, 49, 50, 50, 50], gold=999, cap=50)
    run(game, tmp_path)
    assert hall.levels == [50] * 5


def test_limit_for_level_steps(game, tmp_path):
    hall = Hall(game, [20] * 5, gold=999)
    assert run(game, tmp_path, steps=12) == ["12 Levelschritte"]
    assert sum(hall.levels) == 112


def test_offer_to_buy_resources_is_declined(game, tmp_path):
    hall = Hall(game, [20] * 5, gold=9)
    game.screens["hero"]["actions"][(778, 1767)] = lambda: game.ask(
        "Use 100 Diamonds for more Gold?", icon=True
    )
    assert run(game, tmp_path) == ["0 Levelschritte"]
    assert game.confirmed == []
    assert hall.levels == [20] * 5


def test_first_back_only_closes_something_on_the_hero_page(game, tmp_path):
    """Auf Level 60 blieb die Heldenseite nach dem ersten "Zurück" offen (24.12.2026)."""
    Hall(game, [60] * 5, gold=9, cap=60)
    leave, presses = game.back, []

    def back():
        presses.append(game.state)
        if presses.count("hero") != 1:
            leave()

    game.back = back
    assert run(game, tmp_path) == ["0 Levelschritte"]
    assert presses[:2] == ["hero", "hero"]


def add_upgrade_page(game, hall, at=60):
    """Von Level 60 auf 61 öffnet "Level Up" erst eine eigene Seite. Texte vom 24.12.2026."""
    plain = hall.level_up

    def level_up():
        if hall.levels[hall.open] == at:
            game.state = "upgrade"
        else:
            plain()

    def confirm():
        plain()
        game.state = "hero"

    game.screens["hero"]["actions"][(778, 1767)] = level_up
    game.add("upgrade", [], {(621, 1775): confirm})
    game.screens["upgrade"]["texts"] = lambda: [
        ("Level", 395, 1231), ("60", 395, 1311), ("61", 700, 1314),
        ("This level-up will greatly increase your stats", 541, 1409),
        ("Level Up", 621, 1775), ("983K/2480", 482, 1830), ("1518/745", 815, 1830),
    ]  # fmt: skip
    leave = game.back
    game.back = lambda: setattr(game, "state", "hero") if game.state == "upgrade" else leave()


def test_upgrade_page_at_level_60_is_confirmed(game, tmp_path):
    hall = Hall(game, [60, 60, 60, 60, 61], gold=4)
    add_upgrade_page(game, hall)
    assert run(game, tmp_path) == ["4 Levelschritte"]
    assert hall.levels == [61] * 5


def test_grey_button_is_never_tapped(game, tmp_path):
    hall = Hall(game, [60, 60, 60, 60, 61], gold=0)
    add_upgrade_page(game, hall)
    assert run(game, tmp_path) == ["0 Levelschritte"]
    assert [t for t in game.taps if t[0] == "hero"] == []


def test_stops_if_no_level_is_gained(game, tmp_path):
    """Der Bot öffnete denselben Helden 126 Mal, 45 Minuten lang (24.12.2026)."""
    hall = Hall(game, [60, 60, 60, 60, 61], gold=9)
    game.screens["hero"]["actions"][(778, 1767)] = lambda: setattr(hall, "gold", hall.gold - 1)
    assert run(game, tmp_path) == ["0 Levelschritte"]
    # Je Level ein Versuch. 60 ist ein Zehner und braucht Essence, 61 nicht.
    assert len([t for t in game.taps if t[0] == "hall"]) == 2


def test_goes_on_after_an_animation_without_button(game, tmp_path):
    """Am 31.12.2026 gab es nur ein Level, danach ging er hinaus, obwohl es weitergegangen wäre."""
    hall = Hall(game, [120, 130, 130, 130, 130], gold=9, cap=140)
    plain, until = game.screens["hero"]["texts"], []

    def texts():
        if hall.levels[0] == 121 and not until:
            until.append(game.now + 6)
        animation = until and game.now < until[0]
        return [t for t in plain() if not (animation and t[0] == "Level Up")]

    game.screens["hero"]["texts"] = texts
    run(game, tmp_path)
    assert hall.levels[0] == 129


def test_new_skill_is_closed_and_leveling_goes_on(game, tmp_path):
    """Lifebloom Buds Level 2: Das Fenster kam erst nach einer Animation (25.12.2026)."""
    hall = Hall(game, [66, 70, 70, 70, 70], gold=9)
    plain = hall.level_up
    shown = []

    def level_up():
        plain()
        if hall.levels[0] == 68 and not shown:
            shown.append(game.now)
            game.state = "skill"

    game.screens["hero"]["actions"][(778, 1767)] = level_up
    game.add("skill", [], {(540, 1790): lambda: setattr(game, "state", "hero")})
    game.screens["skill"]["texts"] = lambda: (
        [("Lifebloom Buds Level 2", 538, 1381)]
        + ([("Tap to close", 540, 1790)] if game.now > shown[0] + 3 else [])
    )
    leave = game.back
    game.back = lambda: None if game.state == "skill" else leave()
    run(game, tmp_path)
    assert shown
    assert min(hall.levels) >= 70


@pytest.mark.parametrize(
    ("levels", "blocked", "expected"),
    [
        ([80, 81, 81, 81, 84], set(), (84, 1)),  # der niedrigste zuerst
        ([80, 81, 81, 81, 84], {80}, (90, 2)),  # ohne Essence der nächste, in einem Zug bis zum Zehner
        ([80, 88, 89, 89, 93], {80}, (90, 2)),  # aber nicht über den Zehner
        ([80, 80, 90, 90, 90], {80}, None),  # 90 auf 91 braucht auch Essence, die ist für 80 gespart
        ([80, 81, 90, 90, 90], {80, 81}, None),
        ([100, 101, 110, 110, 110], {100}, (110, 2)),
        ([101, 101, 101, 101, 101], set(), (110, 1)),
    ],
)
def test_next_hero_to_level(levels, blocked, expected):
    heroes = [(level, number, 868) for number, level in enumerate(levels, 1)]
    assert heroes_task.next_to_level(heroes, blocked) == (expected and (*expected, 868))


def test_others_are_levelled_when_essence_is_missing(game, tmp_path):
    """Faramor brauchte für 81 noch 1100 Hero Essence, da war 812. Hugin auf 81 brauchte keine."""
    hall = Hall(game, [80, 81, 81, 82, 80], gold=999)
    plain, paint = hall.level_up, hall.paint

    def level_up():
        if hall.levels[hall.open] % 10:
            plain()

    def grey(image):
        if game.state == "hero" and hall.levels[hall.open] % 10 == 0:
            gold, hall.gold = hall.gold, 0
            image, hall.gold = paint(image), gold
            return image
        return paint(image)

    game.screens["hero"]["actions"][(778, 1767)] = level_up
    hall.paint = grey
    assert run(game, tmp_path) == ["26 Levelschritte"]
    assert hall.levels == [80, 90, 90, 90, 80]


def test_misread_level_sign_does_not_hide_a_hero():
    """ "Lvil. 120" bei Velara am 31.12.2026: Der Bot levelte deshalb am schwächsten Helden vorbei."""
    lines = [Line("Hands of Resonance", 207, 695), Line("Lvl.130", 140, 958), Line("Lvil. 120", 956, 959)]
    screen = Screen(np.zeros((1920, 1080, 3), np.uint8), lines)
    assert heroes_task.main_heroes(screen) == [(120, 956, 869), (130, 140, 868)]


def with_level_on_page(game, hall):
    plain = game.screens["hero"]["texts"]
    game.screens["hero"]["texts"] = lambda: [*plain(), (f"Level{hall.levels[hall.open]}", 839, 1460)]


def test_goes_on_until_the_page_shows_the_level(game, tmp_path):
    """Er verzählte sich, ging bei 139 hinaus und für das letzte Level noch einmal hinein (01.01.2027)."""
    hall = Hall(game, [130] * 5, gold=10, cap=150)
    with_level_on_page(game, hall)
    plain, lost = hall.level_up, [1]

    def level_up():
        if hall.levels[hall.open] == 134 and lost:
            lost.clear()
            hall.gold -= 0.5  # nur der Vorrat ändert sich, das Level nicht
            return
        plain()

    game.screens["hero"]["actions"][(778, 1767)] = level_up
    hall.gold = 10.5
    visits, show = [], hall.show
    hall.show = lambda index: (visits.append(index), show(index))
    run(game, tmp_path)
    assert max(hall.levels) == 140
    assert visits.count(hall.levels.index(140)) == 1


def test_other_heroes_must_follow_first(game, tmp_path):
    """Statt des Knopfs steht da ein Hinweis, der Bot suchte den Knopf fast eine halbe Minute (01.01.2027)."""
    hall = Hall(game, [140] * 5, gold=9, cap=150)
    plain = game.screens["hero"]["texts"]
    game.screens["hero"]["texts"] = lambda: [t for t in plain() if t[0] != "Level Up"] + [
        ("Hands of Resonance must be", 782, 1768), ("within 10 levels of each other.", 781, 1814)]  # fmt: skip
    hall.open, game.state = 0, "hero"
    assert heroes_task._level_step(game.bot(tmp_path)) is None


def test_impossible_level_is_left_out(game, tmp_path):
    hall = Hall(game, [140, 130, 130, 130, 130], gold=0, cap=150)
    texts = game.screens["hall"]["texts"]
    game.screens["hall"]["texts"] = lambda: [
        ("+Lvl. 1", x, y) if text == "+Lvl. 140" else (text, x, y) for text, x, y in texts()
    ]
    game.state = "hall"
    assert [h[0] for h in heroes_task._read_main_heroes(game.bot(tmp_path))] == [hall.levels[1]] * 4


def test_two_levels_in_one_line_are_two_heroes():
    """Genau so gelesen am 02.01.2027. Der Bot tippte auf x = 639, zwischen die Helden, und levelte nicht."""
    lines = [
        Line("Hands of Resonance", 207, 694), Line("*Lvl.150", 139, 957), Line("Lvl.140", 959, 958),
        Line("Lvl. 140Lvl.140", 639, 958), Line("©Lv1.150", 335, 959),
    ]  # fmt: skip
    screen = Screen(np.zeros((1920, 1080, 3), np.uint8), lines)
    found = heroes_task.main_heroes(screen)
    assert [(level, x) for level, x, _ in found] == [
        (140, 537),
        (140, 741),
        (140, 959),
        (150, 139),
        (150, 335),
    ]


def test_stays_in_the_hall_when_the_hero_does_not_open(game, tmp_path):
    hall = Hall(game, [140] * 5, gold=9, cap=150)
    hall.show = lambda index: None
    assert "0 Levelschritte" in run(game, tmp_path)
    assert game.state != "world"
