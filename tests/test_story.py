import sys

import cv2
import numpy as np
import pytest
from fake_game import OVERVIEW

from afkbot.config import DEFAULTS
from afkbot.errors import NotAvailable
from afkbot.runner import Run
from afkbot.tasks import TASKS, lineup, story
from afkbot.vision import Line, Screen

BAR = [
    ("AFK Progress", 96, 1860), ("Mystical", 311, 1877), ("Resonating", 614, 1878), ("Battle Modes", 463, 1890),
    ("Guild", 769, 1890), ("1st", 226, 126), ("Purchase", 225, 152), ("New", 1023, 50),
]  # fmt: skip
SUMMARY = " In the cave, you find 50 pouches of gold embroidered with the heraldry of the Franz clan."
FORMATION = [
    ("10,909", 152, 65), ("Cliff-Bottom Cave (40, 21)", 551, 65), ("Lvl. 28", 485, 260), ("Lvl. 31", 345, 543),
    ("Lvl. 31", 567, 621), ("Lvl.31", 135, 1372), ("Battle", 633, 1789),
]  # fmt: skip
VICTORY = [
    ("VICTORY", 554, 374),
    ("Victory Rewards", 536, 1240),
    ("620", 576, 1486),
    ("Tap to close", 540, 1770),
]
# Auswahl bei einer Figur, Texte aus dem echten Spiel vom 23.12.2026
NPC = [
    ("Rowan", 251, 1107), ("Ugh! What's that horrendous smell..?", 543, 1211), ("Starter Story", 126, 1345),
    ("Vineyard's Secret", 553, 1399), ("Leave", 539, 1531),
]  # fmt: skip


class World:
    """Läuft nach "Track" zum Ziel. Dort warten der Reihe nach die Ereignisse aus plan."""

    def __init__(self, game, plan):
        self.game, self.plan, self.done = game, list(plan), 0
        self.walk_until = -1.0
        self.at_goal = False
        self.heroes = 5
        game.add("overview", [], {story.TRACK: self.track, story.USE: self.use})
        game.screens["overview"]["texts"] = self.texts
        game.add("talk", [("Chippy", 203, 1308), ("Magister, look!", 521, 1413), ("Skip", 997, 1851)],
                 {(997, 1851): lambda: game.ask(story.SKIP_QUESTION + "?" + SUMMARY, then=self.next)})  # fmt: skip
        game.add("formation", FORMATION, {(633, 1789): "fight"})
        game.add("fight", [])
        game.screens["fight"]["texts"] = self.fight
        game.add("victory", VICTORY, {(540, 1770): self.next})
        game.add("defeat", [("DEFEAT", 540, 300), ("Retry", 749, 1826)])
        game.add("npc", NPC, {(553, 1399): "talk", (539, 1531): lambda: pytest.fail("Leave angetippt")})
        game.add("puzzle", [("Rotate the mirror", 540, 600)])
        self.fight_end = None
        plain = game.screenshot

        def screenshot():
            image = plain()
            if game.state == "overview" and not game.popup:
                if game.now < self.walk_until:
                    image[300:1000, 200:900] = int(game.now * 77) % 200 + 20
                elif self.at_goal and self.plan and self.plan[0] != "nichts":
                    cv2.circle(image, story.USE, 82, (225, 230, 232), -1)
            if game.state == "formation" and not game.popup:
                for x, y in lineup.PORTRAITS[: self.heroes]:
                    image[y - 90 : y + 90, x - 65 : x + 65] = (110, 160, 90)
            return image

        game.screenshot = screenshot

    def texts(self):
        label = self.at_goal and self.plan and self.plan[0] in ("kampf", "verloren", "talk", "puzzle", "npc")
        button = [("Battle", 539, 1312)] if label and self.game.now >= self.walk_until else []
        return [*BAR, *button, ("Starter Story", 759, 361), ("Vineyard's Secret", 840, 412),
                (f"Investigate the West ({self.done}/9)", 848, 494), ("Track", 778, 1461)]  # fmt: skip

    def track(self):
        if not self.at_goal and self.plan and self.plan[0] != "nichts":
            self.walk_until, self.at_goal = self.game.now + 12, True

    def use(self):
        if self.at_goal and self.plan and self.game.now >= self.walk_until:
            self.game.state = {"kampf": "formation", "verloren": "formation"}.get(self.plan[0], self.plan[0])

    def fight(self):
        self.fight_end = self.fight_end or self.game.now + 100
        if self.game.now < self.fight_end:
            return []  # auch ohne lesbare Kampfzeit wartet der Bot das Ende ab
        self.fight_end = None
        self.game.state = "defeat" if self.plan[0] == "verloren" else "victory"
        return []

    def next(self):
        self.plan.pop(0)
        self.done += 1
        self.at_goal = False
        self.game.state = "overview"


def run(game, tmp_path, **config):
    bot = game.bot(tmp_path, story=config)
    TASKS["story"][1](bot)
    return bot.notes


def test_plays_through_talks_and_fights(game, tmp_path):
    world = World(game, ["talk", "kampf", "talk", "nichts"])
    notes = run(game, tmp_path)
    assert world.plan == ["nichts"]
    assert notes[0] == "Story: 3 Schritte, 1 Kämpfe, 2 Gespräche übersprungen"
    assert "Investigate the West (3/9)" in notes[1]
    assert "Rätsel" in notes[2]
    assert list((tmp_path / "debug").glob("*story.png"))


def test_defeat_stops_without_retry(game, tmp_path):
    World(game, ["verloren"])
    assert "Kampf verloren" in run(game, tmp_path)[-1]
    assert [t for t in game.taps if t[0] == "defeat"] == []


def test_unknown_screen_is_left_to_the_player(game, tmp_path):
    World(game, ["puzzle"])
    assert "Unbekannter Bildschirm" in run(game, tmp_path)[-1]
    assert [t for t in game.taps if t[0] == "puzzle"] == []
    assert game.state == "puzzle"


def test_question_with_a_price_symbol_is_declined(game, tmp_path):
    World(game, ["talk"])
    skip = lambda: game.ask(story.SKIP_QUESTION + "?", icon=True)  # noqa: E731
    game.screens["talk"]["actions"][(997, 1851)] = skip
    run(game, tmp_path)
    assert game.confirmed == []


def test_limits(game, tmp_path):
    world = World(game, ["kampf"] * 9)
    assert "Obergrenze von 2 Kämpfen" in run(game, tmp_path, max_kaempfe=2)[-1]
    assert world.done == 2


def test_time_limit(game, tmp_path):
    World(game, ["kampf"] * 9)
    assert run(game, tmp_path, max_minuten=1)[-1] == "Zeit ist um"


def test_without_track_nothing_is_tapped(game, tmp_path):
    with pytest.raises(NotAvailable):
        run(game, tmp_path)
    assert game.taps == []


def test_story_is_off_by_default():
    assert "story" not in DEFAULTS["ablauf"]["aufgaben"]


def test_change_tells_walking_from_standing():
    from afkbot.vision import Screen

    still = np.full((1920, 1080, 3), 80, np.uint8)
    assert story.change(Screen(still), Screen(still + 3)) < story.MOVING
    assert story.change(Screen(still), Screen(still + 60)) > story.MOVING


def test_teleport_is_confirmed_without_ticking_the_box(game, tmp_path):
    """Der Bot lehnte die Frage immer wieder ab und blieb in der Höhle (23.12.2026)."""
    world = World(game, ["talk", "nichts"])
    track = game.screens["overview"]["actions"][story.TRACK]
    question = "Don't remind for 7 days Teleport to the Waystone closest to the target?"
    asked = []

    def ask():
        if not asked:
            game.ask(question, then=lambda: asked.append(1))
        else:
            track()

    game.screens["overview"]["actions"][story.TRACK] = ask
    run(game, tmp_path)
    assert game.confirmed[0] == question
    assert world.done == 1


@pytest.mark.parametrize("extra", [{"icon": True}, {"text": " Costs 20"}])
def test_teleport_with_a_price_is_declined(game, tmp_path, extra):
    World(game, ["nichts"])
    text = story.TELEPORT_QUESTION + "?" + extra.pop("text", "")
    game.screens["overview"]["actions"][story.TRACK] = lambda: game.ask(text, **extra)
    run(game, tmp_path)
    assert game.confirmed == []


def test_chest_is_opened_before_walking_on(game, tmp_path):
    world = World(game, ["reward", "talk", "nichts"])
    world.at_goal = True
    game.add("reward", [("Tap to close", 540, 1770)], {(540, 1770): world.next})
    notes = run(game, tmp_path)
    assert game.taps[0] == ("overview", *story.USE)
    assert world.done == 2
    assert "1 Mal eine Truhe angetippt" in notes


def test_chest_without_effect_does_not_block_the_story(game, tmp_path):
    world = World(game, ["talk", "nichts"])
    plain = game.screenshot

    def screenshot():
        image = plain()
        if game.state == "overview" and not game.popup and not world.at_goal and world.plan == ["nichts"]:
            cv2.circle(image, story.USE, 82, (225, 230, 232), -1)
        return image

    game.screenshot = screenshot
    run(game, tmp_path)
    assert game.taps.count(("overview", *story.USE)) < 12


def test_quest_is_chosen_when_talking_to_a_figure(game, tmp_path):
    """Bei Rowan blieb der Bot stehen, weil er die Auswahl nicht kannte (23.12.2026)."""
    world = World(game, ["npc", "kampf", "nichts"])
    run(game, tmp_path)
    assert ("npc", 553, 1399) in game.taps
    assert world.done == 2


@pytest.mark.parametrize("way_out", ["Leave", "Not yet.", "See you later!"])
@pytest.mark.parametrize("title", ["Vineyard's Secret", "Another Quest"])
def test_way_out_of_the_choice_may_have_any_name(game, tmp_path, way_out, title):
    """Bei Cassadee hieß der letzte Eintrag "Not yet." statt "Leave" (23.12.2026)."""
    world = World(game, ["npc", "nichts"])
    texts = [*NPC[:-2], (title, 553, 1399), (way_out, 537, 1533)]
    game.screens["npc"]["texts"] = [
        Line(t, x, y, 50 if t == "Starter Story" else x - 100) for t, x, y in texts
    ]
    plain = game.read
    game.read = lambda image: (
        game.screens["npc"]["texts"] if game.state == "npc" and not game.popup else plain(image)
    )
    run(game, tmp_path)
    assert ("npc", 553, 1399) in game.taps
    assert world.done == 1


def test_figure_without_the_quest_is_left_to_the_player(game, tmp_path):
    World(game, ["npc"])
    game.screens["npc"]["texts"] = [("Rowan", 251, 1107), ("Shop", 553, 1399), ("Leave", 539, 1531)]
    assert "Unbekannter Bildschirm" in run(game, tmp_path)[-1]
    assert [t for t in game.taps if t[0] == "npc"] == []


def test_game_stays_where_the_player_has_to_go_on(game, tmp_path):
    """Der Lauf wollte danach zur Hauptansicht und startete dafür das Spiel neu (23.12.2026)."""
    World(game, ["puzzle"])
    bot = game.bot(tmp_path)
    Run(["story"]).execute(bot)
    assert game.state == "puzzle"
    assert game.starts == 0
    game.screens["overview"]["texts"] = OVERVIEW
    game.state = "puzzle"
    Run(["story", "post"]).execute(bot)
    assert game.state != "puzzle"


@pytest.mark.parametrize("start", ["talk", "npc", "victory"])
def test_goes_on_in_the_middle_of_the_story(game, tmp_path, start):
    """Aus einem Gespräch kam der Bot mit "Zurück" nicht heraus und startete das Spiel neu."""
    world = World(game, ["talk", "nichts"])
    game.state = start
    game.back = lambda: pytest.fail("Zurück gedrückt")
    run(game, tmp_path)
    assert world.done == 1
    assert game.starts == 0


def test_no_fight_with_an_incomplete_team(game, tmp_path):
    World(game, ["kampf"])
    question = "Your formation is incomplete. Start the battle anyway?"
    game.screens["formation"]["actions"][(633, 1789)] = lambda: game.ask(question)
    assert "bitte Helden aufstellen" in run(game, tmp_path)[-1]
    assert game.confirmed == []
    assert game.state == "formation"


def test_speech_bubble_is_not_part_of_the_quest():
    from afkbot.vision import Screen

    lines = [
        Line("Vineyard's Secret", 840, 412, 725),
        Line("Lord Franz, and we'll act accordingly.", 650, 560, 340),
    ]
    assert story.quest_text(Screen(np.zeros((1920, 1080, 3), np.uint8), lines)) == ("Vineyard's Secret",)


WHITE, PINK, SHADOW = (244, 250, 253), (159, 168, 194), (193, 202, 206)


def paint(image, buttons):
    """Malt die Knöpfe einer Figur in den Farben des echten Spiels. Der letzte ist rosa."""
    image[1300:1870] = (221, 231, 236)
    for number, (_, _, y) in enumerate(buttons):
        image[y - 56 : y + 50, 15:1060] = PINK if number == len(buttons) - 1 else WHITE
        image[y + 50 : y + 70, 15:1060] = SHADOW


class Minstrel:
    """Eine Figur ohne Quest. Nach jeder Antwort kommt dieselbe Auswahl wieder."""

    def __init__(self, game, *options):
        self.game, self.picked = game, []
        texts = [*options, "Leave"]
        self.buttons = [(text, 545, 1267 + 132 * i) for i, text in enumerate(texts)]
        actions = {(545, y): lambda text=text: self.pick(text) for text, _, y in self.buttons}
        game.add("minstrel", [("Minstrel", 265, 1105), ("Oddly poetic or just odd?", 543, 1200)], actions)
        plain, read = game.screenshot, game.read

        def screenshot():
            image = plain()
            if game.state == "minstrel" and not game.popup:
                paint(image, self.buttons)
            return image

        def words(image):
            if game.state == "minstrel" and not game.popup:
                return [Line(t, x, y, 314) for t, x, y in self.buttons]
            return read(image)

        game.screenshot, game.read = screenshot, words

    def pick(self, text):
        self.picked.append(text)
        if text == "Leave":
            self.game.state = "overview"


@pytest.mark.parametrize(
    "options", [["What is that you are singing?"], ["Who are you?", "Where am I?", "Why?"]]
)
def test_every_button_is_used_before_the_last_one(game, tmp_path, options):
    """Beim Minnesänger blieb der Bot stehen. Gewünscht: immer einen Knopf, nur nicht den letzten."""
    world = World(game, ["minstrel"])
    figure = Minstrel(game, *options)
    game.state = "minstrel"
    notes = run(game, tmp_path)
    assert figure.picked[: len(options) + 1] == [*options, "Leave"]
    assert "Rätsel" in notes[-1]
    assert world.done == 0


def test_answer_that_moves_the_story_on(game, tmp_path):
    world = World(game, ["minstrel", "nichts"])
    figure = Minstrel(game, "What is that you are singing?")
    game.screens["minstrel"]["actions"][(545, 1267)] = lambda: (figure.picked.append("Frage"), world.next())
    run(game, tmp_path)
    assert figure.picked == ["Frage"]
    assert world.done == 1


def test_shops_are_never_chosen(game, tmp_path):
    World(game, ["minstrel"])
    figure = Minstrel(game, "Show me your shop", "I want to buy something", "Hello!")
    game.state = "minstrel"
    run(game, tmp_path)
    assert set(figure.picked) == {"Hello!", "Leave"}


def test_no_fight_without_five_heroes(game, tmp_path):
    World(game, ["kampf"]).heroes = 2
    assert "Nur 2 von 5 Helden" in run(game, tmp_path)[-1]
    assert [t for t in game.taps if t[0] == "formation"] == []


CONDITIONS = [
    ("Unlock Conditions", 376, 582), ("Unlock Vineclad Fields 3", 390, 715), ("AFK Progress", 721, 829),
    ("Complete AFK Stage 30", 381, 849), ("22/30", 762, 861),
]  # fmt: skip


def locked(game, monkeypatch, wins):
    """Das nächste Gebiet braucht AFK Stage 30. Der Bot gewinnt dafür wins Stages."""
    world = World(game, ["schloss", "talk", "nichts"])
    done, goals = [22], []
    plain = world.texts
    game.screens["overview"]["texts"] = lambda: (
        plain() + ([(t.replace("22/", f"{done[0]}/"), x, y) for t, x, y in CONDITIONS] if world.panel else [])
    )
    world.panel = False
    use = game.screens["overview"]["actions"][story.USE]

    def tap():
        if world.at_goal and world.plan[0] == "schloss":
            world.panel = done[0] < 30
            if not world.panel:
                world.next()
        else:
            use()

    game.screens["overview"]["actions"][story.USE] = tap

    def formation(_bot):
        world.panel = False
        game.state = "formation"

    def push(bot, _name, goal):
        goals.append(goal)
        done[0] += min(wins, goal)
        game.state = "overview"

    monkeypatch.setattr(story.stages, "open_afk_formation", formation)
    monkeypatch.setattr(story.stages, "push", push)
    return world, goals


def test_missing_stages_are_played_and_the_story_goes_on(game, tmp_path, monkeypatch):
    """Das Gebiet östlich von Southville braucht AFK Stage 30, geschafft waren 22 (23.12.2026)."""
    world, goals = locked(game, monkeypatch, wins=8)
    notes = run(game, tmp_path)
    assert goals == [8]
    assert world.done == 2
    assert "Für das nächste Gebiet fehlt AFK Stage 30, spiele ab Stage 23" in notes


def test_stages_are_tried_only_once(game, tmp_path, monkeypatch):
    world, goals = locked(game, monkeypatch, wins=3)
    notes = run(game, tmp_path)
    assert goals == [8]
    assert world.done == 0
    assert "fehlt AFK Stage 30, geschafft ist 25" in notes[-1]


def test_stages_can_be_switched_off(game, tmp_path, monkeypatch):
    _, goals = locked(game, monkeypatch, wins=8)
    assert "fehlt AFK Stage 30" in run(game, tmp_path, stages_freispielen=False)[-1]
    assert goals == []


def test_other_conditions_are_left_to_the_player(game, tmp_path):
    world = World(game, ["nichts"])
    plain = world.texts
    game.screens["overview"]["texts"] = lambda: [*plain(), *CONDITIONS[:2], ("Reach Level 60", 381, 849)]
    assert "noch gesperrt" in run(game, tmp_path)[-1]


def test_bright_ground_is_no_button():
    from afkbot.vision import Screen

    image = np.full((1920, 1080, 3), 210, np.uint8)
    assert not story.usable(Screen(image))
    image[:] = 60
    cv2.circle(image, story.USE, 82, (225, 230, 232), -1)
    assert story.usable(Screen(image))


def test_enemy_in_the_way_is_approached_and_fought(game, tmp_path):
    """Auf der Brücke blieb "Track" zu weit vor Hypofiend stehen, der Bot sah keinen Knopf (23.12.2026)."""
    world = World(game, ["schwerter", "nichts"])
    plain = world.texts
    enemy = [("Hypofiend", 857, 620), ("Lvl. 41", 875, 650)]
    game.screens["overview"]["texts"] = lambda: [*plain(), *(enemy if world.plan[0] == "schwerter" else [])]
    game.screens["overview"]["actions"][story.TRACK] = lambda: None
    game.screens["overview"]["actions"][story.USE] = lambda: (
        setattr(game, "state", "formation") if world.at_goal and world.plan[0] == "schwerter" else None
    )
    walks = []

    def swipe(x1, y1, x2, y2, ms):
        walks.append((x2 - x1, y2 - y1))
        world.at_goal = len(walks) >= 2

    game.swipe = swipe
    notes = run(game, tmp_path)
    # Danach fehlt das nächste Ziel, dort sieht sich der Bot noch einmal um.
    assert walks[2:] == story.AROUND
    assert walks[0][0] > 100 and walks[0][1] < 0  # nach rechts oben, dort steht er
    assert world.done == 1
    assert notes[0].startswith("Story: 1 Schritte, 1 Kämpfe")
    assert not any("Hypofiend" in note for note in notes)


def test_enemy_out_of_reach_does_not_trap_the_bot(game, tmp_path):
    world = World(game, ["nichts"])
    plain = world.texts
    game.screens["overview"]["texts"] = lambda: [*plain(), ("Lvl. 41", 875, 680)]
    walks = []
    game.swipe = lambda *args: walks.append(args)
    assert "Rätsel" in run(game, tmp_path)[-1]
    assert len(walks) == story.MAX_APPROACHES + len(story.AROUND)


def card(image, x, y):
    cv2.rectangle(image, (x - 63, y - 90), (x + 63, y + 90), (240, 245, 250), -1)


def test_item_is_used_and_then_the_quest_goes_on(game, tmp_path):
    """Set the Circle (0/3): erst auf den Zweig drücken, dann wieder auf "Track" (24.12.2026)."""
    world = World(game, ["nichts"])
    circles, used = [0], []
    plain = world.texts
    game.screens["overview"]["texts"] = lambda: [
        *plain()[:-2],
        (f"Set the Circle ({circles[0]}/3)", 890, 494),
        plain()[-1],
    ]

    def use():
        used.append(1)
        circles[0] += 1

    game.screens["overview"]["actions"][story.ITEMS[0]] = use
    shot = game.screenshot

    def screenshot():
        image = shot()
        if game.state == "overview" and circles[0] < 3:
            card(image, *story.ITEMS[0])
        return image

    game.screenshot = screenshot
    notes = run(game, tmp_path)
    assert len(used) == 3
    assert "Set the Circle (3/3)" in notes[1]
    # Nach jedem Einsatz kommt "Track" an die Reihe.
    first = game.taps.index(("overview", *story.ITEMS[0]))
    assert game.taps[first + 1] == ("overview", *story.TRACK)


def test_item_without_effect_does_not_trap_the_bot(game, tmp_path):
    World(game, ["nichts"])
    shot = game.screenshot

    def screenshot():
        image = shot()
        for place in story.ITEMS[:2]:
            card(image, *place)
        return image

    game.screenshot = screenshot
    assert "Rätsel" in run(game, tmp_path)[-1]
    taps = [t[1:] for t in game.taps if t[1:] in story.ITEMS]
    assert set(taps) == set(story.ITEMS[:2])
    assert len(taps) <= story.MAX_ITEMS


def test_known_puzzle_comes_with_its_solution():
    text = story.solution(("Starter Story", "Golden Banquet", "Adjust Trap Door (0/1)"))
    assert "oben der Kopf, in der Mitte die Hand und unten das Schwert" in text
    assert story.solution(("Starter Story", "Set the Circle (0/3)")) == ""


def fade_track(game, world, seconds):
    """Nach dem ersten Schritt ist "Track" eine Weile ausgeblendet."""
    since = []

    def texts():
        if world.done == 1:
            since.append(game.now)
            if game.now < since[0] + seconds:
                return world.texts()[:-1]
        return world.texts()

    game.screens["overview"]["texts"] = texts


def test_waits_while_track_is_faded_out(game, tmp_path):
    """Beim Klettern war der Knopf kurz ausgeblendet, der Bot gab sofort auf (25.12.2026)."""
    world = World(game, ["talk", "talk", "nichts"])
    fade_track(game, world, 6)
    assert run(game, tmp_path)[0].startswith("Story: 2 Schritte")


def test_stops_if_track_never_comes_back(game, tmp_path):
    fade_track(game, World(game, ["talk", "talk"]), 9999)
    assert "'Track' ist nicht zu sehen" in run(game, tmp_path)[-1]


def add_hold_button(game, world, needed, readable=True):
    """Fix Merlin's Seal (0/1): goldener Knopf, darüber "TAP & HOLD" (25.12.2026)."""
    holds = []

    def shown():
        return world.done == 0 and game.state == "overview" and not game.popup

    def swipe(x1, y1, x2, y2, ms):
        if (x1, y1) == (x2, y2) == story.USE and shown():
            holds.append(ms)
            if ms >= needed:
                world.done = 1

    shot, texts = game.screenshot, world.texts

    def screenshot():
        image = shot()
        if shown():
            cv2.circle(image, story.USE, 82, (50, 180, 240), -1)
        return image

    game.swipe, game.screenshot = swipe, screenshot
    label = [("TAP&HOLD", 538, 1115)] if readable else []
    game.screens["overview"]["texts"] = lambda: texts() + (label if shown() else [])
    return holds


@pytest.mark.parametrize("readable", [True, False])
def test_button_is_held(game, tmp_path, readable):
    world = World(game, ["nichts"])
    holds = add_hold_button(game, world, needed=3000, readable=readable)
    assert run(game, tmp_path)[0].startswith("Story: 1 Schritte")
    assert holds == [4000]


def test_button_is_held_longer_if_needed(game, tmp_path):
    holds = add_hold_button(game, World(game, ["nichts"]), needed=6000)
    run(game, tmp_path)
    assert holds == [4000, 7000]


def test_holding_without_effect_ends(game, tmp_path):
    holds = add_hold_button(game, World(game, ["nichts"]), needed=99999)
    assert "Bitte hier selbst weiterspielen" in run(game, tmp_path)[-1]
    assert holds == [4000, 7000, 10000]


def test_looks_around_before_giving_up(game, tmp_path):
    """Steht der Knopf ein paar Schritte neben dem Ziel, findet ihn der Bot beim Umsehen."""
    world = World(game, ["nichts", "talk", "nichts"])
    moves = []

    def swipe(x1, y1, x2, y2, _ms):
        if (x1, y1) == story.JOYSTICK:
            moves.append((x2 - x1, y2 - y1))
            if len(moves) == 2:
                world.plan.pop(0)
                world.at_goal = True

    game.swipe = swipe
    assert run(game, tmp_path)[0].startswith("Story: 1 Schritte")
    assert moves[:2] == story.AROUND[:2]
    assert len(moves) == 2 + len(story.AROUND)  # je Aufgabe nur einmal


def test_several_plants_are_cleansed_one_after_another(game, tmp_path):
    """Clear out Corruption: Jede geschaffte Pflanze zählt neu, auch wenn der Text gleich bleibt."""
    world = World(game, ["nichts"])
    plants, holds = [5], []

    def swipe(x1, y1, x2, y2, ms):
        if (x1, y1) == (x2, y2) == story.USE:
            holds.append(ms)
            plants[0] -= 1
            world.at_goal = False

    def button():
        # Nach jeder Pflanze muss die Figur erst mit "Track" zur nächsten laufen.
        return plants[0] and world.at_goal and game.state == "overview" and not game.popup

    def track():
        world.at_goal = True
        world.walk_until = game.now + 5

    shot = game.screenshot

    def screenshot():
        image = shot()
        if button():
            cv2.circle(image, story.USE, 82, (50, 180, 240), -1)
        return image

    game.screens["overview"]["actions"][story.TRACK] = track
    game.swipe, game.screenshot = swipe, screenshot
    run(game, tmp_path)
    assert holds == [4000] * 5


def test_reading_errors_are_not_a_new_quest():
    """Lesefehler aus dem Lauf vom 25.12.2026, dadurch fing das Zählen immer wieder von vorn an."""
    base = ("Starter Story", "Whispering Woods", "Explore Human Camp (0/1)")
    for text in ("Explore Human Camp (0/", "Explore Human Camp (0/)", "Explore HumanCamp (0/1)"):
        assert story.quest_key((*base[:2], text)) == story.quest_key(base)
    assert story.quest_key(("The Bay Twigs (1/3)",)) != story.quest_key(("The Bay Twigs(2/3)",))
    assert story.quest_key(("Talk to Lyca (0/1)",)) != story.quest_key(base)


def test_picture_is_kept_for_the_call_for_help(game, tmp_path):
    World(game, ["nichts"])
    bot = game.bot(tmp_path)
    story.run(bot)
    assert bot.picture.name.endswith("_story.png")


def test_waiting_time_of_an_area_is_reported(game, tmp_path, monkeypatch):
    """Thorned Sage: Stage 255 fehlt, und das Gebiet öffnet erst in 8 Stunden (25.12.2026)."""
    monkeypatch.setattr(sys.modules[__name__], "CONDITIONS", [*CONDITIONS, ("Unlocks in 8h 31m", 342, 980)])
    locked(game, monkeypatch, wins=3)
    assert f"{story.WAITING} 8h 31m. Bitte hier" in run(game, tmp_path)[-1]


def test_message_board_is_closed(game, tmp_path):
    """Am Ziel öffnete der Knopf "Cairn Posting" mit Nachrichten anderer Spieler (25.12.2026)."""
    World(game, ["nichts"])
    game.add("board", [("Cairn Posting", 232, 70), ("Create", 634, 1793)], {(634, 1793): "falsch"})
    game.state = "overview"
    use = game.screens["overview"]["actions"]
    use[story.TRACK] = lambda: setattr(game, "state", "board") if not game.backs else None
    leave = game.back

    def back():
        game.backs += 1
        leave()

    game.backs, game.back = 0, back
    notes = run(game, tmp_path)
    assert "Unbekannter Bildschirm" not in notes[-1]
    assert game.backs == 1


GRASS = cv2.GaussianBlur(np.random.default_rng(1).integers(0, 256, (5000, 5000), np.uint8), (0, 0), 6)
GRASS = cv2.normalize(GRASS, None, 20, 230, cv2.NORM_MINMAX)


class Clues:
    """Drei Hinweise liegen im Gebiet, "Track" bewegt die Figur nicht mehr. Ein Zaun steht im Weg."""

    def __init__(self, game, places, walls=()):
        self.game, self.places, self.here, self.total = game, list(places), np.zeros(2), len(places)
        self.walls = walls or [(-201, -199, -150, 150)]  # links, rechts, oben, unten
        game.add("overview", [], {story.USE: self.use})
        game.screens["overview"]["texts"] = self.texts
        self.plain = game.screenshot
        game.screenshot, game.swipe = self.screenshot, self.swipe

    def texts(self):
        lines = [("Search For Clues (0/1)", 870, 493 + 46 * i) for i in range(len(self.places))]
        return [
            *BAR,
            ("Starter Story", 759, 361),
            ("Corrupted Outcome", 840, 412),
            *lines,
            ("Track", 778, 1461),
        ]

    def near(self):
        return next((p for p in self.places if np.hypot(*(np.array(p) - self.here)) < 110), None)

    def screenshot(self):
        image = self.plain()
        if self.game.state == "overview" and not self.game.popup:
            x, y = (self.here + 2500).astype(int).clip(0, 3800)
            image[260:1400, 150:930] = GRASS[y : y + 1140, x : x + 780, None]
            image[340:560, 700:930] = 0  # die Quest darüber bleibt stehen
            for place in self.places:
                x, y = (np.array(place) - self.here + story.PLAYER).astype(int)
                y -= story.MARKER_ABOVE
                if 0 < x < 1080 and 0 < y < 1900:
                    cv2.ellipse(image, (int(x), int(y)), (23, 29), 0, 0, 360, (10, 10, 170), -1)
                    cv2.ellipse(image, (int(x), int(y)), (13, 17), 0, 0, 360, (40, 150, 255), -1)
            if self.near():
                cv2.circle(image, story.USE, 82, (225, 230, 232), -1)
        return image

    def swipe(self, x1, y1, x2, y2, ms):
        way = np.array([x2 - x1, y2 - y1]) / 130 * ms * 0.4
        for _ in range(400):
            # An einer Wand rutscht die Figur langsam entlang, wie im Spiel.
            for part in (way / 400, np.array([way[0] / 1000, 0]), np.array([0, way[1] / 1000])):
                x, y = goal = self.here + part
                if not any(left < x < right and top < y < low for left, right, top, low in self.walls):
                    self.here = goal
                    break

    def use(self):
        if self.near():
            self.places.remove(self.near())


def test_red_markers_lead_to_the_clues(game, tmp_path):
    """MarmeladenSoos, 28.12.2026: "Track" bringt nichts mehr, aber die roten Rauten zeigen den Weg."""
    world = Clues(game, [(-360, -390), (130, -290), (-360, 40)])
    bot = game.bot(tmp_path, story={"max_minuten": 10})
    TASKS["story"][1](bot)
    assert world.places == []


@pytest.mark.parametrize(
    "walls",
    [
        [(-300, 60, -140, -90)],  # quer davor, rechts kürzer
        [(-60, 300, -140, -90)],  # links kürzer
        [(-300, 120, -140, -90), (70, 120, -140, 60)],  # eine Ecke, erst ein Stück zurück
        [(-320, 40, -140, -90), (-320, -270, -140, 80)],
        [(-420, 700, -250, -90)],  # breite Wand wie am 30.12.2026, erst weit zur Seite kommt er vorbei
        [(-700, 420, -250, -90)],
    ],
)
def test_walks_around_obstacles(game, tmp_path, walls):
    """Fynkenflug, 30.12.2026: Der Bot lief immer wieder gegen dieselben Strohballen."""
    world = Clues(game, [(-135, -260)], walls)
    TASKS["story"][1](game.bot(tmp_path, story={"max_minuten": 10}))
    assert world.places == []


def test_unreachable_marker_is_given_up(game, tmp_path):
    ring = [(-260, 260, -260, -240), (-260, 260, 240, 260), (-260, -240, -260, 260), (240, 260, -260, 260)]
    world = Clues(game, [(-135, -500)], ring)
    bot = game.bot(tmp_path, story={"max_minuten": 20})
    TASKS["story"][1](bot)
    assert len(world.places) == 1
    assert story.CALL_FOR_HELP in bot.notes[-1]


def test_gives_up_on_markers_after_some_minutes(game, tmp_path, monkeypatch):
    """Fynkenflug, 30.12.2026: Schafft er es längere Zeit nicht, soll er etwas anderes tun."""
    monkeypatch.setattr(story, "MARKER_SECONDS", 30)
    ring = [(-260, 260, -260, -240), (-260, 260, 240, 260), (-260, -240, -260, 260), (240, 260, -260, 260)]
    Clues(game, [(-135, -500)], ring)
    bot = game.bot(tmp_path, story={"max_minuten": 20})
    TASKS["story"][1](bot)
    assert "Ich komme nicht zu den roten Rauten" in bot.notes[-1] and story.CALL_FOR_HELP in bot.notes[-1]
    assert game.now < 120


@pytest.mark.parametrize("way", [(0, -89), (20, 0), (200, 0), (150, 200), (-300, 0)])
def test_measures_how_far_he_walked(game, way):
    world = Clues(game, [(0, -9000)])
    game.state = "overview"
    before = Screen(game.screenshot())
    world.here = np.array(way, float)
    assert story.walked(before, Screen(game.screenshot()), way) == pytest.approx(way, abs=6)


def test_too_far_to_measure(game):
    world = Clues(game, [(0, -9000)])
    game.state = "overview"
    before = Screen(game.screenshot())
    world.here = np.array([500.0, 0])
    assert story.walked(before, Screen(game.screenshot()), (1, 0)) is None


def test_red_markers_are_told_apart_from_other_red_things():
    image = np.zeros((1920, 1080, 3), np.uint8)
    cv2.ellipse(image, (300, 600), (23, 29), 0, 0, 360, (10, 10, 170), -1)  # ohne Zeichen
    cv2.ellipse(image, (600, 600), (23, 29), 0, 0, 360, (10, 10, 170), -1)
    cv2.ellipse(image, (600, 600), (13, 17), 0, 0, 360, (40, 150, 255), -1)
    assert story.quest_markers(Screen(image)) == [(600, 600)]


def test_guide_cards_do_not_stop_the_story(game, tmp_path):
    """Vor dem Kampf erklärte das Spiel "Explosive Barrel" auf fünf Karten (29.12.2026)."""
    for page in range(1, 6):
        lines = [("Tap the Explosive Barrel during", 528, 1201), (f"-{page}/5-", 540, 1496),
                 ("Guide entry unlocked. Earned x30", 519, 1579)]  # fmt: skip
        game.add(f"card{page}", lines, {(926, 1094): f"card{page + 1}"})
    game.state = "card1"
    player = story.Story(game.bot(tmp_path))
    for _ in range(5):
        assert player._talk(player.bot.look())
    assert game.state == "overview"
    assert (player.unknown, player.events) == (0, 0)
