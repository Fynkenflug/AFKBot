import cv2
import numpy as np
import pytest
from fake_game import OVERVIEW

from afkbot.errors import BotError
from afkbot.tasks import TASKS, chests, story
from afkbot.vision import Line, Screen

FORMATION = [("Lvl. 28", 485, 260), ("Lvl. 31", 345, 543), ("Lvl. 31", 567, 621), ("Battle", 633, 1789)]
GOLD, WHITE = (45, 180, 248), (232, 236, 240)


@pytest.fixture(autouse=True)
def forget():
    chests.memory = chests.Memory()


def draw_boss(image, x, y):
    """Braune Truhe mit weißen Hörnern, Farben aus dem echten Bild vom 25.12.2026."""
    cv2.rectangle(image, (x - 24, y - 20), (x + 24, y - 4), (27, 53, 129), -1)
    cv2.rectangle(image, (x - 14, y - 10), (x + 14, y + 2), WHITE, -1)


def draw_chest(image, x, y):
    """Wie im Spiel: Deckel, Fuge und Kasten, in der Mitte ein dunkles Schloss."""
    cv2.rectangle(image, (x - 18, y - 14), (x + 18, y - 2), GOLD, -1)
    cv2.rectangle(image, (x - 16, y + 1), (x + 16, y + 15), GOLD, -1)
    cv2.circle(image, (x, y + 2), 6, (70, 90, 60), -1)


def draw_button(image, chest=True, sword=False):
    x, y = story.USE
    cv2.circle(image, (x, y), 82, (225, 230, 232), -1)
    dark = (70, 75, 85)
    if sword:
        cv2.rectangle(image, (x - 25, y - 30), (x + 25, y + 30), (40, 130, 235), -1)
    elif chest:
        cv2.rectangle(image, (x - 38, y - 28), (x + 38, y + 3), dark, -1)
        cv2.rectangle(image, (x - 30, y + 10), (x + 30, y + 37), dark, -1)
    else:
        cv2.rectangle(image, (x - 40, y - 30), (x - 5, y + 30), dark, -1)
        cv2.circle(image, (x + 28, y + 18), 14, dark, -1)


class Map:
    """Eine Karte von 2400 x 2600. Der Ausschnitt lässt sich verschieben, am Rand geht es nicht weiter."""

    SIZE = (2400, 2600)

    def __init__(self, game, places, me=(700, 900), blocked=(), short=(), guards=(), fog=0):
        self.game, self.places, self.me = game, list(places), me
        self.blocked, self.short = blocked, list(short)  # short: bleibt ein Stück davor stehen
        self.pushes = 0
        self.guards = dict(guards)  # Truhe -> "sofort", "kampf" oder "stark"
        self.awake = False  # der Knopf kommt erst nach einem Schritt
        self.opened, self.shoes, self.extra = [], [], []
        self.knob, self.view, self.chosen, self.target = 1162, (0, 0), None, None
        self.covered = {}  # Truhe -> was dort darüberliegt und zuerst ausgewählt ist
        self.above = None
        self.bosses = {}  # Boss-Truhe -> Level
        self.far = ()  # hier tut der Schuh nichts
        self.stones, self.teleports = [], []  # Wegsteine
        self.beside = False  # nach dem Kampf steht die Figur schon an der Truhe
        self.walk_until = -1.0
        noise = np.random.default_rng(1).integers(40, 110, (65, 60), np.uint8)
        land = cv2.cvtColor(cv2.resize(noise, self.SIZE), cv2.COLOR_GRAY2BGR)
        # fog: so breit ist der schwarze Bereich rund um die Karte, in den man noch wischen kann
        self.fog = fog
        self.ground = cv2.copyMakeBorder(land, fog, fog, fog, fog, cv2.BORDER_CONSTANT, value=0)
        self.regions = []  # Namen unten auf der Karte
        self.attacked = False  # das Kampffeld geht beim Hinlaufen von selbst auf
        game.add("fight", FORMATION, {(633, 1789): self.fight})
        game.add(
            "won", [("Victory Rewards", 536, 1240), ("Tap to close", 540, 1770)], {(540, 1770): self.next}
        )
        game.add("defeat", [("DEFEAT", 540, 300), ("Retry", 749, 1826)])
        actions = {chests.MINIMAP: self.open_map, story.USE: self.use}
        game.add("overview", [], actions)
        game.screens["overview"]["texts"] = self.world_texts
        game.add("map", [])
        game.screens["map"]["texts"] = self.texts
        game.add("reward", [("Tap to close", 540, 1770)], {(540, 1770): "overview"})
        self.plain, self.tap = game.screenshot, game.tap
        game.screenshot, game.tap, game.swipe = self.screenshot, self.touch, self.swipe

    def world_texts(self):
        level = [("Lvl. 20", 540, 760)] if self.guarded() else []
        return [*OVERVIEW, ("1st", 227, 125), ("Purchase", 227, 152), *self.extra, *level]

    def guarded(self):
        return self.target in self.guards and self.game.now >= self.walk_until

    def fight(self):
        self.game.state = "defeat" if self.guards[self.target] == "stark" else "won"

    def next(self):
        del self.guards[self.target]
        self.game.state = "overview"
        if not self.beside:
            self.target = None  # die Figur steht noch nicht an der Truhe

    def open_map(self):
        self.game.state, self.chosen, self.above = "map", None, None
        self.view = self.clip(self.me[0] - 215, self.me[1] - 1050)

    def clip(self, x, y):
        return (
            min(max(x, -self.fog), self.SIZE[0] + self.fog - 1080),
            min(max(y, -self.fog), self.SIZE[1] + self.fog - 1920),
        )

    def zoomed(self):
        return abs(self.knob - chests.ZOOM) < 60

    def shown(self, place):
        return place[0] - self.view[0], place[1] - self.view[1]

    def texts(self):
        lines = [("Holistone", 215, 65), ("Exploration Progress 47%", 268, 145)]
        if not self.zoomed():
            x, y = self.shown(self.me)
            lines.append(("266;154", x, y + 40))
        if self.above:
            x, y = self.list_row()
            lines += [(self.above, x, y - 70), ("Chest", x, y), ("Memories of Eras", 540, 1700)]
        elif self.chosen and self.target in self.stones:
            lines.append(("Waystone", self.chosen[0], self.chosen[1] + 125))
        elif self.chosen and self.target not in self.bosses:
            lines.append(("Plain Chest", self.chosen[0], self.chosen[1] + 125))
        return lines + self.regions

    def list_row(self):
        return self.chosen[0], self.chosen[1] + 160

    def screenshot(self):
        image, game = self.plain(), self.game
        if game.state == "overview" and not game.popup:
            self.draw_world(image)
        elif game.state == "map" and not game.popup:
            self.draw_map(image)
        elif game.state == "fight":
            self.draw_arrow(image)
            cv2.circle(image, (1016, 1075), 46, WHITE, -1)  # "Formations"
        return image

    def draw_arrow(self, image):
        cv2.rectangle(image, (19, 1723), (188, 1866), WHITE, -1)

    def draw_world(self, image):
        ready = self.target and self.target not in (*self.blocked, *self.short)
        if self.game.now < self.walk_until:
            image[300:1000, 200:900] = int(self.game.now * 77) % 200 + 20
        elif self.guarded():
            if self.awake:
                draw_button(image, sword=True)
        elif ready:
            draw_button(image)
        if self.target in self.short:
            x, y = chests.MINI_ME
            cv2.rectangle(image, (x - 8, y - 50), (x + 8, y - 36), GOLD, -1)

    def draw_map(self, image):
        x, y = self.view[0] + self.fog, self.view[1] + self.fog
        image[:] = self.ground[y : y + 1920, x : x + 1080]
        self.draw_arrow(image)
        cv2.line(image, (1019, 600), (1019, 1170), (90, 90, 90), 9)
        cv2.line(image, (1019, self.knob), (1019, 1170), WHITE, 9)
        cv2.circle(image, (1019, self.knob), 16, WHITE, -1)
        for place in self.places if self.zoomed() else ():
            draw_chest(image, *self.shown(place))
        for place in self.bosses if not self.zoomed() else ():
            draw_boss(image, *self.shown(place))
        for place in self.stones:
            x, y = self.shown(place)
            cv2.rectangle(image, (x - 13, y - 25), (x + 13, y + 25), (220, 130, 160), -1)
        if self.above:  # die Liste verdeckt auch den Regler
            x, y = self.list_row()
            cv2.rectangle(image, (x - 110, y - 100), (x + 110, y - 40), WHITE, -1)
            cv2.rectangle(image, (x - 110, y - 30), (x + 110, y + 30), (60, 60, 60), -1)
            image[590:1185, 1000:1040] = 60
        for side in (-71, 71) if self.chosen else ():
            cv2.circle(image, (self.chosen[0] + side, self.chosen[1] - 128), 57, WHITE, -1)

    def swipe(self, x1, y1, x2, y2, _ms):
        if self.game.state != "map":
            assert (x1, y1) == story.JOYSTICK
            self.pushes += 1
            self.awake = True
            if self.pushes == 2:
                self.short.clear()
            return
        if x1 == x2 == 1019 and abs(y1 - self.knob) < 20:
            self.knob = y2
        else:
            self.view = self.clip(self.view[0] + x1 - x2, self.view[1] + y1 - y2)

    def touch(self, x, y):
        if self.game.state != "map" or self.game.popup:
            self.tap(x, y)
        elif abs(x - 104) < 60 and abs(y - 1794) < 60:
            self.game.state, self.chosen = ("map", None) if self.chosen else ("overview", None)
        elif self.above and np.hypot(*np.subtract(self.list_row(), (x, y))) < 30:
            self.above = None
        elif self.chosen and (x, y) in [self.shown(stone) for stone in self.stones]:
            self.target = next(stone for stone in self.stones if self.shown(stone) == (x, y))
            self.chosen = (x, y)
        elif self.chosen:
            if abs(x - self.chosen[0] - 71) < 40 and abs(y - self.chosen[1] + 128) < 40:
                assert not self.above, "läuft zum Angelplatz"
                if self.target in self.far:
                    return
                if self.target in self.stones:
                    self.teleports.append(self.target)
                    self.game.state, self.me, self.far = "overview", self.target, ()
                    return
                self.shoes.append(self.target)
                self.game.state, self.walk_until = "overview", self.game.now + 6
                self.me = self.target
                if self.attacked and self.target in self.guards:
                    self.game.state = "fight"
        else:
            hit = [
                p
                for p in [*self.places, *self.bosses, *self.stones]
                if np.hypot(*np.subtract(self.shown(p), (x, y))) < 30
            ]
            self.target = hit[0]
            self.chosen, self.above = (x, y), self.covered.get(self.target)

    def use(self):
        if self.guarded():
            if self.guards[self.target] == "sofort":
                self.next()
            else:
                self.game.state = "fight"
            return
        if self.target and self.target not in self.blocked:
            if self.target in self.bosses:
                del self.bosses[self.target]
            else:
                self.places.remove(self.target)
            self.opened.append(self.target)
            self.target = None
            self.game.state = "reward"


def run(game, tmp_path, **options):
    bot = game.bot(tmp_path, truhen=options)
    TASKS["truhen"][1](bot)
    return bot.notes


def test_chests_all_over_the_map_are_collected(game, tmp_path):
    places = [(800, 1000), (2150, 1100), (300, 2050)]
    world = Map(game, places)
    notes = run(game, tmp_path, max_minuten=60)
    assert sorted(world.opened) == sorted(places)
    assert world.opened[0] == (800, 1000)  # die nächste zuerst
    assert notes == ["3 Truhen geöffnet, 0 nicht", "Keine weitere Truhe gefunden"]
    assert game.state == "overview"


def test_unreachable_chest_is_given_up(game, tmp_path):
    world = Map(game, [(800, 1000), (1000, 1300)], blocked=[(800, 1000)])
    notes = run(game, tmp_path, max_minuten=60)
    assert world.shoes.count((800, 1000)) == chests.MAX_TRIES
    assert world.opened == [(1000, 1300)]
    assert notes[0] == "1 Truhen geöffnet, 1 nicht"


def test_chest_below_something_else_is_picked_from_the_list(game, tmp_path):
    """Am 25.12.2026 lief er zu "Packed Shoal" statt zur Truhe und wartete dort vergeblich."""
    world = Map(game, [(800, 1000)])
    world.covered = {(800, 1000): "Packed Shoal"}
    notes = run(game, tmp_path, max_minuten=30)
    assert world.opened == [(800, 1000)]
    assert notes[0] == "1 Truhen geöffnet, 0 nicht"


def test_limit_and_time(game, tmp_path):
    world = Map(game, [(800, 1000), (1000, 1300)])
    assert run(game, tmp_path, anzahl=1)[-1] == "Eingestellte Anzahl erreicht"
    assert len(world.opened) == 1
    assert run(game, tmp_path, max_minuten=0.1)[-1] == "Zeit ist um"


def test_teleport_is_confirmed(game, tmp_path):
    world = Map(game, [(800, 1000)])
    plain = world.touch

    def touch(x, y):
        walking = game.state == "map" and world.chosen
        plain(x, y)
        if walking and not game.confirmed:
            game.ask(chests.TELEPORT_QUESTION + "?")

    game.tap = touch
    assert run(game, tmp_path)[0] == "1 Truhen geöffnet, 0 nicht"
    assert len(game.confirmed) == 1


def test_nothing_is_paid_on_the_way(game, tmp_path):
    world = Map(game, [(800, 1000)])
    plain = world.touch

    def costs(x, y):
        walking = game.state == "map" and world.chosen
        plain(x, y)
        if walking:
            game.ask("Use 50 Diamonds to teleport?", icon=True)

    game.tap = costs
    assert run(game, tmp_path)[0] == "0 Truhen geöffnet, 1 nicht"
    assert game.confirmed == []


def test_only_golden_chests_count():
    """Braune Truhen mit Level gehören zu Gegnern, die Legende unten rechts ist keine Truhe."""
    image = np.zeros((1920, 1080, 3), np.uint8)
    draw_chest(image, 409, 576)
    draw_chest(image, 1027, 1755)
    cv2.rectangle(image, (680, 765), (738, 805), (40, 60, 120), -1)
    (found,) = chests.map_chests(Screen(image))
    assert found == pytest.approx((409, 576), abs=2)


def test_chests_close_together_with_sparkles_are_found():
    """Golden Wheatshire: zwei Truhen überlappen sich, daneben Funkelsterne (25.12.2026)."""
    image = np.zeros((1920, 1080, 3), np.uint8)
    draw_chest(image, 541, 769)
    draw_chest(image, 569, 785)
    for x, y in ((598, 770), (541, 803)):
        cv2.fillPoly(image, [np.array([(x - 10, y), (x, y - 10), (x + 10, y), (x, y + 10)])], GOLD)
    assert chests.map_chests(Screen(image))[0] == pytest.approx((541, 769), abs=2)


def test_walks_the_last_steps_itself(game, tmp_path):
    """Der Schuh ließ die Figur ein Stück vor den Truhen stehen (25.12.2026)."""
    world = Map(game, [(800, 1000)], short=[(800, 1000)])
    assert run(game, tmp_path)[0] == "1 Truhen geöffnet, 0 nicht"
    assert world.pushes == 2


def test_map_with_a_chosen_chest_is_closed_with_the_arrow(game, tmp_path):
    """ "Zurück" half dort nicht, der Bot startete sogar das Spiel neu (25.12.2026)."""
    world = Map(game, [(800, 1000)])
    plain, back = game.read, game.back
    shows = lambda line: not line.text.startswith("Plain Chest")  # noqa: E731
    game.read = lambda image: [line for line in plain(image) if shows(line)]
    game.back = lambda: None if game.state == "map" else back()
    assert run(game, tmp_path)[0] == "0 Truhen geöffnet, 1 nicht"
    assert game.state == "overview" and world.shoes == [] and game.starts == 0


def test_shoe_is_the_right_button_and_needs_a_chest():
    image = np.zeros((1920, 1080, 3), np.uint8)
    for x in (338, 480):
        cv2.circle(image, (x, 447), 57, WHITE, -1)
    assert chests.shoe(Screen(image, [Line("Plain Chest", 408, 699, 300)])) == pytest.approx(
        (480, 447), abs=2
    )
    # Große Gebietsnamen direkt am Knopf stören nicht.
    cv2.rectangle(image, (530, 420), (640, 470), WHITE, -1)
    assert chests.shoe(Screen(image, [Line("Plain Chest", 408, 699, 300)])) == pytest.approx(
        (480, 447), abs=4
    )
    assert chests.shoe(Screen(image, [Line("Holistone", 408, 699, 300)])) is None


def test_price_next_to_the_minimap_still_stops_the_bot(game, tmp_path):
    """Nur "1st Purchase" weit links darf bleiben (25.12.2026), ein Preis bei der Karte nicht."""
    world = Map(game, [(800, 1000)])
    world.extra.append(("€ 4,99", 800, 250))
    with pytest.raises(BotError):
        run(game, tmp_path)
    assert not [t for t in game.taps if abs(t[1] - chests.MINIMAP[0]) < 60 and t[2] < 300]


def test_button_of_a_person_is_no_chest():
    """Bei Yalena stand ein Knopf mit Karten und Flasche ohne Text (25.12.2026)."""
    for chest in (True, False):
        image = np.full((1920, 1080, 3), 60, np.uint8)
        draw_button(image, chest)
        overview = Screen(image, [Line(t, x, y, x - 50) for t, x, y in OVERVIEW])
        assert story.usable(overview)
        assert chests.can_open(overview) is chest


@pytest.mark.parametrize("kind", ["sofort", "kampf"])
def test_enemy_in_front_of_a_chest_is_beaten_first(game, tmp_path, monkeypatch, kind):
    """Vor der Truhe standen Gegner mit "Lvl. 20" und ein Knopf mit orangem Schwert (25.12.2026)."""
    teams = []
    monkeypatch.setattr(chests.lineup, "quick_fill", lambda _bot: teams.append(1) or 5)
    world = Map(game, [(800, 1000)], guards={(800, 1000): kind})
    notes = run(game, tmp_path)
    assert world.opened == [(800, 1000)]
    assert notes[:2] == ["1 Truhen geöffnet, 0 nicht", "1 Gegner davor besiegt"]
    assert len(teams) == (kind == "kampf")


def test_chest_is_left_out_after_a_defeat(game, tmp_path, monkeypatch):
    monkeypatch.setattr(chests.lineup, "quick_fill", lambda _bot: 5)
    world = Map(game, [(800, 1000), (1000, 1300)], guards={(800, 1000): "stark"})
    notes = run(game, tmp_path)
    assert world.shoes.count((800, 1000)) == 1
    assert world.opened == [(1000, 1300)]
    assert notes[0] == "1 Truhen geöffnet, 1 nicht"


def test_chest_far_away_on_the_minimap_is_another_one():
    image = np.zeros((1920, 1080, 3), np.uint8)
    x, y = chests.MINI_ME
    cv2.rectangle(image, (x + 82, y - 6), (x + 98, y + 8), GOLD, -1)
    assert np.hypot(*chests.minimap_chest(Screen(image))) > chests.MINI_NEAR


def test_battlefield_that_opens_on_the_way_is_fought(game, tmp_path, monkeypatch):
    """Der Bot hielt das Kampffeld für die Karte und schloss es fünfmal (25.12.2026)."""
    monkeypatch.setattr(chests.lineup, "quick_fill", lambda _bot: 5)
    world = Map(game, [(800, 1000)], guards={(800, 1000): "kampf"})
    world.attacked = True
    notes = run(game, tmp_path)
    assert world.opened == [(800, 1000)]
    assert notes[:2] == ["1 Truhen geöffnet, 0 nicht", "1 Gegner davor besiegt"]


def test_best_team_fights_for_the_chest_without_dragging(game, tmp_path, monkeypatch):
    """Ziehen klappt auf diesen Feldern nicht und dauerte über eine Minute (25.12.2026)."""
    checked = []
    monkeypatch.setattr(chests.lineup, "prepare_anywhere", lambda _bot, drag: checked.append(drag) or 5)
    world = Map(game, [(800, 1000)], guards={(800, 1000): "kampf"})
    run(game, tmp_path)
    assert world.opened == [(800, 1000)]
    assert checked == [False]


def test_same_chest_is_known_by_its_place(game, tmp_path):
    hunt = chests.Hunt(game.bot(tmp_path))
    ground = np.random.default_rng(2).integers(0, 255, (2, 1920, 1080, 3), np.uint8)
    first = hunt._known(Screen(ground[0]), (612, 1027), ("395;179", (612, 1027)))
    hunt.memory.tried.append(first)
    other = Screen(ground[1])
    assert hunt._known(other, (612, 1027), ("395;179", (614, 1026))) is first
    assert hunt._known(other, (612, 1027), ("395;179", (700, 1026))) is not first
    assert hunt._known(other, (612, 1027), ("401;170", (612, 1027))) is not first


def test_black_area_beside_the_map_does_not_end_the_search(game, tmp_path):
    """Am Kartenrand verlor der Bot im Schwarzen die Orientierung (25.12.2026)."""
    places = [(2150, 300), (300, 2350), (2200, 2400)]
    world = Map(game, places, me=(2200, 300), fog=1600)
    notes = run(game, tmp_path)
    assert sorted(world.opened) == sorted(places)
    assert notes[-1] == "Keine weitere Truhe gefunden"


def test_other_regions_are_searched_at_the_end(game, tmp_path, monkeypatch):
    """Rund um die Figur ist nichts mehr, aber im Dark Forest. Gesperrte Gebiete bleiben zu."""
    monkeypatch.setattr(chests, "RINGS", 0)
    monkeypatch.setattr(chests, "REGION_RINGS", 0)
    world = Map(game, [(1900, 2000)])
    names = [("100%", 91, 1659), ("Holistone", 192, 1658), ("3%", 622, 1658), ("Dark Forest", 746, 1659)]
    world.regions = [*names, ("0%", 893, 1658), ("Vaduso M", 985, 1658), ("Veil of", 581, 1844)]
    touch, tapped = world.touch, []

    def tap(x, y):
        if game.state == "map" and y == chests.REGIONS_Y:
            tapped.append(x)
            world.view = world.clip(1400, 1100)
        else:
            touch(x, y)

    game.tap = tap
    assert run(game, tmp_path, anzahl=1)[0] == "1 Truhen geöffnet, 0 nicht"
    assert tapped == [702]


def test_one_error_does_not_end_a_long_run(game, tmp_path, monkeypatch):
    world = Map(game, [(800, 1000)])
    search, calls = chests.Hunt._search, []

    def broken(self, *args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise BotError("Beim Suchen ist die Karte zugegangen")
        return search(self, *args, **kwargs)

    monkeypatch.setattr(chests.Hunt, "_search", broken)
    messages = []
    monkeypatch.setattr("afkbot.discord.notify", lambda _root, text, _files: messages.append(text))
    run(game, tmp_path)
    assert world.opened == [(800, 1000)]
    assert messages == ["Truhen: 1 geöffnet, 0 Kämpfe gewonnen. Keine weitere Truhe gefunden."]


def test_bosses_come_after_the_golden_chests(game, tmp_path, monkeypatch):
    """MarmeladenSoos: Am Ende gab es nur noch Kisten mit Bossen, die soll er auch machen (27.12.2026)."""
    monkeypatch.setattr(chests.lineup, "quick_fill", lambda _bot: 5)
    strong, weak, gold = (500, 1000), (900, 1200), (800, 1000)
    world = Map(game, [gold], guards={strong: "kampf", weak: "kampf"})
    world.bosses, world.beside = {strong: 90, weak: 31}, True
    levels = lambda hunt, _screen, chest: 31 if chest[0] - hunt_x(world) == weak[0] else 90  # noqa: E731
    monkeypatch.setattr(chests.Hunt, "_level", levels)
    notes = run(game, tmp_path)
    assert world.opened == [gold, weak, strong]
    assert notes[:3] == ["3 Truhen geöffnet, 0 nicht", "2 davon mit Boss", "2 Gegner davor besiegt"]
    assert notes[-1] == "Keine weitere Truhe gefunden"


def hunt_x(world):
    return -world.view[0]


def test_stronger_bosses_are_left_out_after_a_defeat(game, tmp_path, monkeypatch):
    monkeypatch.setattr(chests.lineup, "quick_fill", lambda _bot: 5)
    world = Map(game, [], guards={(800, 1000): "stark", (1100, 1200): "stark"})
    world.bosses = {(800, 1000): 90, (1100, 1200): 110}
    monkeypatch.setattr(
        chests.Hunt, "_level", lambda _hunt, _s, chest: 90 if chest[0] + world.view[0] < 950 else 110
    )
    run(game, tmp_path)
    assert world.shoes == [(800, 1000)]
    assert chests.memory.lost_level == 90


def test_next_run_does_not_try_the_same_chest_again(game, tmp_path):
    """In jedem Stück von 30 Minuten lief er wieder zu denselben Truhen (27.12.2026)."""
    world = Map(game, [(800, 1000)], blocked=[(800, 1000)])
    run(game, tmp_path)
    before = list(world.shoes)
    assert run(game, tmp_path)[0] == "0 Truhen geöffnet, 0 nicht"
    assert world.shoes == before


def test_stops_when_nothing_works_for_a_while(game, tmp_path):
    places = [(300 + 400 * i, 700 + 400 * k) for i in range(4) for k in range(3)]
    world = Map(game, places, blocked=places)
    notes = run(game, tmp_path, geduld_minuten=1)
    # Danach sieht er noch nach den Truhen mit Boss, hier gibt es keine.
    assert notes[-1] == "Keine weitere Truhe gefunden"
    assert len(world.shoes) < len(places)
    bosses = [(500, 1000), (900, 1200), (1300, 1000), (1300, 1500)]
    chests.memory = chests.Memory(chests.date.today(), gold_done=True)
    world.bosses, world.blocked = dict.fromkeys(bosses, 30), [*places, *bosses]
    assert run(game, tmp_path, geduld_minuten=1)[-1] == "Seit 1 Minuten hat nichts mehr geklappt"


def test_guide_cards_are_turned_and_closed(game, tmp_path):
    """Die Karten zu "Crystal Defense" hielten ihn am 27.12.2026 über drei Minuten auf."""
    pages = {n: f"card{n}" for n in (1, 2, 3)}
    for n, name in pages.items():
        lines = [
            ("Crystal Defense", 533, 1105),
            (f"-{n}/3-", 539, 1496),
            ("Guide entry unlocked. Earned x30", 519, 1579),
        ]
        game.add(name, lines, {(926, 1094): pages.get(n + 1, name)})
    game.state = "card1"
    game.bot(tmp_path).goto_overview()
    assert game.state == "overview"


def test_regions_are_read_in_one_or_two_pieces(game, tmp_path):
    """Golden Wheatshire (47 %) übersprang er, weil Zahl und Name zu weit auseinanderstanden (27.12.2026)."""
    lines = [("0%", 49, 1659), ("Holistone", 132, 1659), ("47%", 296, 1659), ("Golden Wh...", 416, 1658),
             ("27%Dark Forest", 648, 1659), ("0% Vaduso Mo...", 916, 1658)]  # fmt: skip
    game.add("bar", lines)
    game.state = "bar"
    assert chests.Hunt(game.bot(tmp_path))._regions() == [
        ("Holistone", 88, 0), ("Golden Wh...", 372, 47), ("Dark Forest", 648, 27), ("Vaduso Mo...", 916, 0),
    ]  # fmt: skip


def test_battlefield_where_he_lost_is_known_by_its_place():
    line = Line("Dark Forest (387， 244) ①", 549, 65, 300)
    assert chests.battlefield(Screen(np.zeros((1920, 1080, 3), np.uint8), [line])) == "Dark Forest (387, 244)"


def test_shoe_without_effect_is_noticed_at_once(game, tmp_path):
    """Die Truhe lag in einem anderen Gebiet und die Karte blieb offen (28.12.2026)."""
    world = Map(game, [(800, 1000), (1000, 1300)])
    world.far = [(800, 1000)]
    start = game.now
    notes = run(game, tmp_path, anzahl=1)
    assert world.opened == [(1000, 1300)]
    assert notes[0] == "1 Truhen geöffnet, 1 nicht"
    assert game.now - start < 120


def test_bosses_get_their_turn_when_golden_chests_fail(game, tmp_path, monkeypatch):
    """MarmeladenSoos: Die Truhen mit Boss soll er auch machen. Die Geduld darf vorher nicht enden."""
    monkeypatch.setattr(chests.lineup, "quick_fill", lambda _bot: 5)
    monkeypatch.setattr(chests.Hunt, "_level", lambda *_: 30)
    places = [(300 + 400 * i, 700 + 400 * k) for i in range(4) for k in range(3)]
    world = Map(game, places, blocked=places, guards={(800, 900): "kampf"})
    world.bosses, world.beside = {(800, 900): 30}, True
    run(game, tmp_path, geduld_minuten=1)
    assert world.opened == [(800, 900)]


class Siege:
    """Rund um die Figur stehen Gegner und eine Truhe, über der steht, wie viele schon besiegt sind."""

    def __init__(self, game, guards, chest):
        self.game, self.guards, self.chest, self.total = game, list(guards), chest, len(guards)
        self.fights = 0
        game.add("overview", [], {story.USE: self.use})
        game.screens["overview"]["texts"] = self.texts
        game.add("fight", FORMATION, {(633, 1789): self.win})
        game.add("won", [("Tap to close", 540, 1770)], {(540, 1770): "overview"})
        self.plain = game.screenshot
        game.screenshot, game.swipe = self.screenshot, self.swipe

    def near(self, places):
        return next((p for p in places if np.hypot(*p) < 130), None)

    def texts(self):
        x, y = story.PLAYER
        shown = [("Lvl. 58", x + gx, y + gy - 70) for gx, gy in self.guards if max(abs(gx), abs(gy)) < 450]
        shown.append(("Lvl. 71", x - 100, y))  # der gehört nicht dazu
        chest = (f"{self.total - len(self.guards)}/{self.total}", x + self.chest[0], y + self.chest[1] - 130)
        return [*OVERVIEW, *shown, chest]

    def screenshot(self):
        image, game = self.plain(), self.game
        if game.state == "overview":
            image[300:1000, 200:900] = int(abs(self.chest[0] * 7 + self.chest[1] * 3)) % 200 + 20
            if self.near(self.guards):
                draw_button(image, sword=True)
            elif not self.guards and self.near([self.chest]):
                draw_button(image)
            for gx, gy in self.guards:
                mx, my = chests.MINI_ME[0] + gx // 17, chests.MINI_ME[1] + gy // 17
                cv2.rectangle(image, (mx - 6, my - 2), (mx + 6, my + 2), (20, 110, 250), -1)
        return image

    def swipe(self, x1, y1, x2, y2, ms):
        step = [(x2 - x1) / 130 * ms * 0.4, (y2 - y1) / 130 * ms * 0.4]
        self.guards = [(int(x - step[0]), int(y - step[1])) for x, y in self.guards]
        self.chest = int(self.chest[0] - step[0]), int(self.chest[1] - step[1])

    def use(self):
        if self.near(self.guards):
            self.game.state = "fight"

    def win(self):
        self.guards.remove(self.near(self.guards))
        self.fights += 1
        self.game.state = "won"


def test_all_guards_of_a_boss_chest_are_found_and_beaten(game, tmp_path, monkeypatch):
    """MarmeladenSoos: Über der Truhe steht "0/2", und er muss herumlaufen, um die Gegner zu finden."""
    monkeypatch.setattr(chests.lineup, "quick_fill", lambda _bot: 5)
    world = Siege(game, [(-300, -400), (900, 700)], (250, -150))
    hunt = chests.Hunt(game.bot(tmp_path))
    hunt.boss_level = 58
    assert hunt._siege()
    assert world.fights == hunt.fights == 2


def test_count_above_a_boss_chest():
    image = np.zeros((1920, 1080, 3), np.uint8)
    lines = [Line("Dispel What Remains (0/1)", 839, 495, 600), Line("0/2", 822, 743, 790)]
    assert chests.guards_left(Screen(image, lines)) == (2, (822, 743 + chests.CHEST_BELOW))
    assert chests.guards_left(Screen(image, lines[:1])) is None


def test_boss_chest_is_picked_instead_of_its_enemies():
    """Texte und Positionen aus dem echten Spiel vom 28.12.2026. Ausgewählt war zuerst ein "Item"."""
    image = np.full((1920, 1080, 3), 70, np.uint8)
    image[1140:1212, 530:756] = WHITE
    lines = [("Crimson", 948), ("Treasure", 974), ("Item", 1070), ("Item", 1177)]
    screen = Screen(image, [Line(text, 642, y, 590) for text, y in lines])
    assert chests.other_chosen(screen, "Treasure").y == 974
    image[1140:1212, 530:756] = 70
    image[920:1000, 530:756] = WHITE
    assert chests.other_chosen(screen, "Treasure") is None


def test_teleports_to_a_waystone_when_the_shoe_does_nothing(game, tmp_path):
    """Die Truhe lag in Golden Wheatshire, die Figur stand in Dark Forest (28.12.2026)."""
    world = Map(game, [(800, 1000)])
    world.far, world.stones = [(800, 1000)], [(1000, 1200)]
    notes = run(game, tmp_path)
    assert world.teleports == [(1000, 1200)]
    assert world.opened == [(800, 1000)]
    assert notes[0] == "1 Truhen geöffnet, 0 nicht"


def test_walking_to_one_chest_has_a_limit(game, tmp_path, monkeypatch):
    """Ein Weg, der nie endet, kostet höchstens zwei Minuten."""
    hunt = chests.Hunt(game.bot(tmp_path))
    hunt.until = game.now - 1
    monkeypatch.setattr(hunt, "_push", lambda *_: pytest.fail("läuft noch weiter"))
    assert not hunt._arrive()
    assert not hunt._approach()
