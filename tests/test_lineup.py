import cv2
import numpy as np
import pytest
from fake_game import CREAM, GREEN
from test_team import entry, face

from afkbot.bot import PopupResult
from afkbot.errors import BotError
from afkbot.tasks import arena, lineup, places, portraits, story
from afkbot.vision import Line, Screen

ROLES = {"Valen": "Warrior", "Koko": "Support", "Fay": "Support", "Lenya": "Rogue", "Lucius": "Tank",
         "Cecia": "Marksman", "Solise": "Mage"}  # fmt: skip
PLACE = dict(zip(ROLES, lineup.PORTRAITS, strict=False))
FRONT = [places.TIP, places.LEFT, places.OUTER_L]
SLOTS = [*FRONT, *(p for p in places.FIELD if p not in FRONT)]
ENEMY = ("Lvl. 46", 768, 396)


class Field:
    """Aufstellung: Antippen setzt nach vorn, Ziehen verschiebt oder tauscht."""

    def __init__(self, game, standing):
        self.game, self.standing, self.swipes = game, dict(standing), []
        self.draggable = True
        game.add("prep", [], {(633, 1789): lambda: pytest.fail("Kampf gestartet!")})
        for name, place in PLACE.items():
            game.screens["prep"]["actions"][place] = lambda name=name: self.toggle(name)
        game.screens["prep"]["texts"] = lambda: (
            [("Battle", 633, 1789), ENEMY]
            + [("Lvl. 50", x + 3, y - lineup.LEVEL_ABOVE) for x, y in self.standing.values()]
        )
        game.state = "prep"
        plain = game.screenshot
        game.screenshot = lambda: plain() if game.popup or game.state != "prep" else self.image()
        game.swipe = self.swipe

    def toggle(self, name):
        if name in self.standing:
            del self.standing[name]
        else:
            self.standing[name] = next(s for s in FRONT if s not in self.standing.values())

    def swipe(self, x1, y1, x2, y2, _ms):
        self.swipes.append((x2, y2))
        if not self.draggable:
            return
        start, goal = (
            min(SLOTS, key=lambda s: np.hypot(s[0] - x, s[1] - y)) for x, y in ((x1, y1), (x2, y2))
        )
        if np.hypot(goal[0] - x2, goal[1] - y2) > 60:
            return
        at = {slot: name for name, slot in self.standing.items()}
        if start in at:
            self.standing[at[start]] = goal
            if goal in at and goal != start:
                self.standing[at[goal]] = start

    def image(self):
        image = np.full((1920, 1080, 3), 70, np.uint8)
        for name, (x, y) in sorted(self.standing.items(), key=lambda item: item[1][1]):
            figure = cv2.resize(face(name)[20:, 10:130], (90, 130)) // 2 + 120
            image[y - 110 : y + 20, x - 45 : x + 45] = figure
        cv2.circle(image, (900, 700 + int(self.game.now * 9) % 30), 25, (250, 250, 250), -1)  # Bewegung
        for name, (x, y) in PLACE.items():
            image[y - 90 : y + 90, x - 70 : x + 70] = face(name)
            if name in self.standing:
                area = image[y - 90 : y + 90, x - 70 : x + 70]
                area[:] = cv2.addWeighted(area, 0.25, np.full_like(area, (60, 200, 60)), 0.75, 0)
        return image


@pytest.fixture
def field(game, tmp_path, monkeypatch):
    for name in ROLES:
        portraits.save(tmp_path, name, face(name)[48:132, 22:118])

    def build(standing, order=("Lucius", "Koko", "Cecia", "Valen", "Lenya", "Solise", "Fay")):
        ranked = [entry(name, "A", ROLES[name]) for name in order]
        monkeypatch.setattr(lineup.formation, "own_heroes", lambda _bot: ("heute", ranked))
        return Field(game, standing)

    return build


FOUR = {"Lucius": FRONT[1], "Koko": (402, 966), "Lenya": FRONT[2], "Fay": (557, 966)}


def test_free_place_gets_the_best_free_hero_and_shooters_stand_behind(game, field, tmp_path):
    world = field(FOUR)
    bot = game.bot(tmp_path)
    assert lineup.fill(bot) == 5
    assert world.standing.pop("Cecia") == places.BACK
    assert world.standing == FOUR  # die anderen stehen noch genau dort, auch nach einem Tausch
    assert bot.notes == ["Team aufgefüllt mit Cecia"]


def test_fighters_stay_in_front(game, field, tmp_path):
    world = field({"Lucius": FRONT[1], "Koko": (402, 966), "Cecia": (557, 966), "Fay": (330, 885)})
    assert lineup.fill(game.bot(tmp_path)) == 5
    assert world.standing["Valen"] in FRONT
    assert world.swipes == []


def test_empty_field_gets_a_whole_team(game, field, tmp_path):
    world = field({})
    assert lineup.fill(game.bot(tmp_path)) == 5
    assert set(world.standing) == {"Lucius", "Koko", "Cecia", "Valen", "Lenya"}
    assert world.standing["Koko"][1] > 750
    assert world.standing["Cecia"][1] > 750


def test_shooter_that_cannot_be_moved_is_replaced_by_a_fighter(game, field, tmp_path):
    world = field(FOUR)
    world.draggable = False
    assert lineup.fill(game.bot(tmp_path)) == 5
    assert set(world.standing) == {*FOUR, "Valen"}


def test_full_team_is_not_touched(game, field, tmp_path):
    field({**FOUR, "Valen": FRONT[0]})
    assert lineup.fill(game.bot(tmp_path)) == 5
    assert game.taps == []


def test_without_pictures_nothing_is_tapped(game, field, tmp_path):
    field(FOUR)
    for path in (tmp_path / portraits.FOLDER).iterdir():
        path.unlink()
    assert lineup.fill(game.bot(tmp_path)) == 4
    assert game.taps == []


def test_unexpected_question_stops_the_filling(game, field, tmp_path):
    field(FOUR)
    game.screens["prep"]["actions"] = {PLACE["Cecia"]: lambda: game.ask("Buy a slot for 100 Diamonds?")}
    with pytest.raises(BotError, match="anderer Bildschirm"):
        lineup.fill(game.bot(tmp_path))
    assert game.confirmed == []


def test_story_fills_or_stops(game, field, tmp_path):
    world = field(FOUR)
    bot = game.bot(tmp_path, team={"automatisch": False}, story={"team_auffuellen": False})
    with pytest.raises(story.Stuck, match="Nur 4 von 5"):
        story.need_full_team(bot, bot.look())
    assert world.standing == FOUR
    bot = game.bot(tmp_path, team={"automatisch": False})
    story.need_full_team(bot, bot.look())
    assert len(world.standing) == 5


def test_new_account_fills_by_level(game, field, tmp_path, monkeypatch):
    """Neues Konto ohne helden_scan: Die Helden mit dem höchsten Level kämpfen (28.12.2026)."""
    world = field({})
    for path in (tmp_path / portraits.FOLDER).iterdir():
        path.unlink()
    levels = dict(zip(PLACE.values(), (1, 1, 10, 1, 5, 7, 2), strict=True))
    monkeypatch.setattr(lineup, "hero_level", lambda _bot, _screen, place: levels[place])
    monkeypatch.setattr(
        world, "toggle", lambda name: world.standing.update({name: SLOTS[len(world.standing)]})
    )
    bot = game.bot(tmp_path)
    story.need_full_team(bot, bot.look())
    order = sorted(PLACE, key=lambda name: -levels[PLACE[name]])
    assert list(world.standing) == order[:5]
    assert "5 Helden nach Level aufgestellt" in bot.notes


@pytest.mark.parametrize(("text", "level"), [("Lvl.7", 7), ("Lv1.10", 10), ("Lvil. 5", 5), ("Lvl.", 0)])
def test_hero_level_is_read_under_the_picture(game, tmp_path, text, level):
    """Lesefehler aus dem echten Bild."""
    bot = game.bot(tmp_path)
    screen = bot.look()
    bot.reader = lambda _image: [Line(text, 100, 100)]
    assert lineup.hero_level(bot, screen, lineup.PORTRAITS[0]) == level


def test_many_heroes_are_no_new_account():
    image = np.full((1920, 1080, 3), 230, np.uint8)
    assert not lineup.few_heroes(Screen(image, []))
    for x, y in lineup.PORTRAITS[:7]:
        image[y - 90 : y + 90, x - 70 : x + 70] = face("Valen")
    assert lineup.few_heroes(Screen(image, []))
    for x, y in lineup.PORTRAITS[7:]:
        image[y - 90 : y + 90, x - 70 : x + 70] = face("Koko")
    assert not lineup.few_heroes(Screen(image, []))


# ---- Arena: "Select Opponent" ist keine Rückfrage ----


def opponents(buttons=(177, 540, 903)):
    image = np.full((1920, 1080, 3), CREAM, np.uint8)
    for x in buttons:
        cv2.circle(image, (x, 1326), 75, GREEN, -1)
    return image


@pytest.mark.parametrize(("buttons", "texts"), [
    ((177, 540, 903), []), ((540, 903), []), ((903,), [Line("Select Opponent", 540, 500)]),
])  # fmt: skip
def test_opponents_are_no_question(buttons, texts):
    assert Screen(opponents(buttons), texts).popup() is None


def test_real_question_over_the_arena_is_still_seen():
    image = np.full((1920, 1080, 3), CREAM, np.uint8)
    cv2.circle(image, (864, 1305), 82, GREEN, -1)
    popup = Screen(image, [Line("Select Opponent", 540, 500), Line("Use 100?", 540, 950)]).popup()
    assert popup
    assert popup.confirm[0] == pytest.approx(864, abs=5)


def test_bot_does_not_tap_on_the_opponents_and_arena_takes_the_left_one(game, tmp_path):
    plain = game.screenshot
    game.add("select", [("Select Opponent", 540, 300)])
    game.screenshot = lambda: opponents() if game.state == "select" else plain()
    game.state = "select"
    bot = game.bot(tmp_path)
    assert bot.handle_popup() is PopupResult.NONE
    assert game.taps == []
    chosen = arena.weakest(arena.opponents(bot.look()))
    assert chosen.button[0] == pytest.approx(177, abs=5)


def test_places_from_the_real_level_signs():
    """Texte aus AFK Stage 60 und 22. Einmal mit Symbol davor, einmal zwei Level in einer Zeile."""
    lines = [Line("Lvl.50", 309, 543, 226), Line("Lvl. 50", 268, 619, 226), Line("Lvl. 50", 572, 784, 529)]
    real = [(335, 728), (258, 805), (557, 966)]
    for found, place in zip(lineup.hexes(Screen(None, lines)), real, strict=True):
        assert np.hypot(found[0] - place[0], found[1] - place[1]) < 12
    both = lineup.hexes(Screen(None, [Line("Lvl. 31. Lvl. 31", 405, 541, 268)]))
    assert [x for x, _ in both] == pytest.approx([485, 335], abs=8)
