"""Ganze Teams aufstellen: falsche Helden austauschen, Fernkämpfer nach hinten."""

import cv2
import numpy as np
import pytest
from test_lineup import FRONT, SLOTS, Field
from test_team import entry, face

from afkbot import team
from afkbot.errors import BotError, NotAvailable
from afkbot.guide.modes import ARENA, STAGES, tier_in
from afkbot.invest import Hero
from afkbot.tasks import TASKS, arena, lineup, places, portraits, stages, story

ROLES = {
    "Lucius": "Tank", "Cecia": "Marksman", "Lenya": "Rogue", "Koko": "Support", "Valen": "Warrior",
    "Fay": "Support", "Antandra": "Tank", "Bonnie": "Marksman", "Hewynn": "Support", "Shadewing": "Rogue",
    "Lily May": "Rogue", "Hammie": "Tank", "Faramor": "Rogue", "Silven": "Marksman",
}  # fmt: skip
BEST = ["Antandra", "Koko", "Faramor", "Silven", "Bonnie"]
PLACES = places.layout([entry(name, "S", ROLES[name]) for name in BEST])
OLD_PLACES = [(485, 728), (557, 966), (335, 728), (402, 966), (480, 885)]  # so stand es vorher
OLD = {"Lucius": FRONT[0], "Cecia": FRONT[1], "Lenya": FRONT[2], "Valen": SLOTS[3], "Fay": SLOTS[4]}


class LongList(Field):
    """14 Helden in drei Reihen. Wischen zwischen den Bildern bewegt die Liste."""

    def __init__(self, game, standing):
        self.row = 0
        super().__init__(game, standing)
        game.screens["prep"]["actions"] = {(633, 1789): lambda: pytest.fail("Kampf gestartet!")}
        for i, place in enumerate(lineup.PORTRAITS):
            game.screens["prep"]["actions"][place] = lambda i=i: self.tap_card(i)

    def tap_card(self, i):
        i += self.row * 6
        if i < len(ROLES):
            name = list(ROLES)[i]
            if name in self.standing or len(self.standing) < 5:
                self.toggle(name)

    def toggle(self, name):
        if name in self.standing:
            del self.standing[name]
        else:
            self.standing[name] = next(s for s in SLOTS if s not in self.standing.values())

    def swipe(self, x1, y1, x2, y2, ms):
        if y1 > 1200:
            assert x1 == x2 == lineup.LIST_GAP
            self.row = min(max(self.row + (1 if y2 < y1 else -1), 0), 1)
        else:
            super().swipe(x1, y1, x2, y2, ms)

    def image(self):
        image = np.full((1920, 1080, 3), 70, np.uint8)
        for name, (x, y) in sorted(self.standing.items(), key=lambda item: item[1][1]):
            image[y - 110 : y + 20, x - 45 : x + 45] = (
                cv2.resize(face(name)[20:, 10:130], (90, 130)) // 2 + 120
            )
        for name, (x, y) in zip(list(ROLES)[self.row * 6 :], lineup.PORTRAITS, strict=False):
            area = image[y - 90 : y + 90, x - 70 : x + 70]
            area[:] = face(name)
            if name in self.standing:
                area[:] = cv2.addWeighted(area, 0.25, np.full_like(area, (60, 200, 60)), 0.75, 0)
        return image


@pytest.fixture(autouse=True)
def forget(monkeypatch):
    monkeypatch.setattr(lineup, "accepted", {})


@pytest.fixture
def world(game, tmp_path, monkeypatch):
    for name in ROLES:
        portraits.save(tmp_path, name, face(name)[48:132, 22:118])

    def build(standing=OLD, best=BEST):
        ranked = [entry(n, "S", ROLES[n]) for n in best] + [
            entry(n, "C", r) for n, r in ROLES.items() if n not in best
        ]
        monkeypatch.setattr(lineup.formation, "own_heroes", lambda _bot, _mode=STAGES: ("heute", ranked))
        return LongList(game, standing)

    return build


def test_wrong_heroes_are_replaced_and_everyone_stands_right(game, world, tmp_path):
    field = world()
    bot = game.bot(tmp_path)
    assert lineup.arrange(bot) == 5
    assert set(field.standing) == set(BEST)
    assert field.standing == {name: PLACES[name.lower()] for name in BEST}
    assert field.row == 0
    assert bot.notes[0].startswith("Team für AFK Stages: Antandra, Koko")


def test_right_team_is_not_touched(game, world, tmp_path):
    field = world({name: PLACES[name.lower()] for name in BEST})
    assert lineup.arrange(game.bot(tmp_path)) == 5
    assert [t for t in game.taps if t[0] == "prep"] == []
    assert [s for s in field.swipes if s[1] < 1200] == []


def test_right_team_on_the_wrong_places_is_moved(game, world, tmp_path):
    """Bis zum 28.12.2026 standen alle Fernkämpfer rechts am Rand statt hinter dem Tank."""
    field = world(dict(zip(BEST, OLD_PLACES, strict=True)))
    lineup.arrange(game.bot(tmp_path))
    assert field.standing == {name: PLACES[name.lower()] for name in BEST}


def test_blocked_place_is_accepted_the_next_time(game, world, tmp_path):
    """Sonst stellt er das Team auf so einem Feld vor jedem Kampf neu auf."""
    field = world()
    swipe, blocked = field.swipe, PLACES["silven"]

    def stop(x1, y1, x2, y2, ms):
        if (x2, y2) != blocked:
            swipe(x1, y1, x2, y2, ms)

    game.swipe = stop
    bot = game.bot(tmp_path)
    lineup.arrange(bot)
    assert set(field.standing) == set(BEST)
    assert blocked not in field.standing.values()
    taps = len(game.taps)
    lineup.arrange(bot)
    assert len(game.taps) == taps


def test_nothing_changes_if_someone_on_the_field_is_unknown(game, world, tmp_path):
    field = world()
    (tmp_path / portraits.FOLDER / "cecia.png").unlink()
    with pytest.raises(lineup.NotChanged, match="erkannt"):
        lineup.arrange(game.bot(tmp_path))
    assert field.standing == OLD
    assert game.taps == []


def test_old_team_comes_back_if_dragging_fails(game, world, tmp_path):
    field = world()
    field.draggable = False
    with pytest.raises(BotError, match="ließ sich nicht richtig aufstellen"):
        lineup.arrange(game.bot(tmp_path))
    assert set(field.standing) == set(OLD)


def test_story_uses_the_best_team(game, world, tmp_path):
    field = world()
    bot = game.bot(tmp_path)
    story.need_full_team(bot, bot.look())
    assert set(field.standing) == set(BEST)


def test_team_can_be_switched_off(game, world, tmp_path):
    field = world()
    lineup.prepare(game.bot(tmp_path, team={"automatisch": False}), STAGES)
    assert field.standing == OLD


def test_without_scan_the_team_stays(game, world, tmp_path, monkeypatch):
    field = world()

    def missing(*_):
        raise NotAvailable("Es gibt noch keinen Helden-Scan")

    monkeypatch.setattr(lineup.formation, "own_heroes", missing)
    lineup.prepare(game.bot(tmp_path), STAGES)
    assert field.standing == OLD


def test_stages_and_arena_ask_for_their_own_team(game, tmp_path, monkeypatch):
    modes = []
    monkeypatch.setattr(lineup, "prepare", lambda _bot, mode, skip=(): modes.append(mode))
    game.add("prep", [("Records", 300, 1800), ("Battle", 850, 1789)], {(850, 1789): "end"})
    # Nach dem Ergebnis kam am 27.12.2026 noch ein zweites Fenster, "Tier Promotion".
    game.add("end", [("Adept I", 292, 1276), ("1339/1450", 953, 1280), ("Tap to close", 540, 1800)],
             {(540, 1800): "promotion"})  # fmt: skip
    game.add("promotion", [("Tier Promotion", 540, 600), ("Tap to close", 540, 1813)], {(540, 1813): "arena"})
    game.add("arena", [("Challenge", 540, 1800)])
    game.state = "prep"
    stages._best_team(game.bot(tmp_path))
    assert arena._fight(game.bot(tmp_path)) == "Adept I, 1339 von 1450 Punkten"
    assert modes == [STAGES, ARENA]
    assert game.state == "arena"


def test_modes_have_different_teams():
    """Die Helden von MarmeladenSoos am 24.12.2026."""
    own = [("Faramor", "A", "Rogue"), ("Silven", "A", "Marksman"), ("Solise", "B", "Support"),
           ("Aurora", "B", "Mage"), ("Koko", "B", "Support"), ("Thador", "B", "Tank"),
           ("Bonnie", "B", "Marksman"), ("Lily May", "C", "Rogue")]  # fmt: skip

    def best(mode):
        return {e[0].name for e in team.choose([entry(n, tier_in(mode, n, t), r) for n, t, r in own])}

    assert best(STAGES) == {"Thador", "Solise", "Faramor", "Silven", "Aurora"}
    assert "Faramor" not in best(ARENA)
    assert {"Thador", "Solise", "Silven"} < best(ARENA)


def test_new_heroes_keep_their_general_tier():
    assert tier_in(ARENA, "Taichi & Agumon", "S") == "S"
    assert tier_in(ARENA, "Faramor", "A") == "B"
    assert tier_in(STAGES, "Elijah and Lailah", "A") == "S"


def test_tower_allows_only_one_faction():
    light = (Hero("Silven"), "S", "A-Level Lightbearer Marksman")
    heroes = [light, entry("Solise", "B", "Support")]
    assert [e[0].name for e in team.choose(heroes, "Wilder")] == ["Solise"]


@pytest.mark.parametrize(
    ("saves", "note"), [(True, "hat das Team gespeichert"), (False, "nicht gespeichert")]
)
def test_task_fights_once_so_that_the_game_saves_the_team(game, world, tmp_path, monkeypatch, saves, note):
    field = world()
    fights = []

    def fight(_bot):
        fights.append(set(field.standing))
        if not saves:
            field.standing = dict(OLD)
        return stages.Outcome.WON

    monkeypatch.setattr(stages, "open_afk_formation", lambda _bot: None)
    monkeypatch.setattr(stages, "_waitready", lambda *_, **__: True)
    monkeypatch.setattr(stages, "_fight", fight)
    bot = game.bot(tmp_path)
    TASKS["team_aufstellen"][1](bot)
    assert fights == [set(BEST)]
    assert "gewonnen" in bot.notes[2]
    assert note in bot.notes[3]
    assert game.state == "overview"


def test_list_is_back_at_the_top_if_someone_further_down_is_unknown(game, world, tmp_path):
    """Sonst sucht das Auffüllen danach in der falschen Ansicht."""
    standing = {**OLD, "Faramor": SLOTS[5]}
    del standing["Fay"]
    field = world(standing, ["Antandra", "Koko", "Bonnie", "Silven", "Lily May"])
    (tmp_path / portraits.FOLDER / "faramor.png").unlink()
    with pytest.raises(lineup.NotChanged, match="erkannt"):
        lineup.arrange(game.bot(tmp_path))
    assert field.row == 0
    assert field.standing == standing


class Given(LongList):
    """Die ersten count Helden gibt das Spiel vor: türkis, mit Schloss (25.12.2026)."""

    def __init__(self, game, standing, count):
        self.count = count
        super().__init__(game, standing)
        for i, place in enumerate(lineup.PORTRAITS[:count]):
            game.screens["prep"]["actions"][place] = lambda i=i: pytest.fail(
                f"Vorgegebener Held {i} angetippt"
            )

    def image(self):
        image = super().image()
        if self.row == 0:
            for x, y in lineup.PORTRAITS[: self.count]:
                area = image[y - 90 : y + 90, x - 70 : x + 70]
                area[:] = cv2.addWeighted(area, 0.25, np.full_like(area, (140, 140, 40)), 0.75, 0)
                if x == 285:  # rote Haare: Das Bild wirkt grau statt türkis, nur das Schild bleibt
                    area[:] = (110, 100, 105)
                area[:26, :70] = (168, 160, 59)  # Schild "Ally", Farbe aus dem echten Spiel
        return image


def test_team_given_by_the_game_is_kept(game, world, tmp_path):
    world()
    Given(game, {}, 5)
    bot = game.bot(tmp_path)
    story.need_full_team(bot, bot.look())
    assert game.taps == []
    assert bot.notes == ["Das Spiel hat das Team vorgegeben"]


def test_three_given_heroes_leave_two_places(game, world, tmp_path):
    """Strange Situation, Defeat Thorned Guards (25.12.2026): Der zweite wurde nicht erkannt."""
    world()
    field = Given(game, {}, 3)
    assert lineup.given_heroes(game.bot(tmp_path).look()) == 3
    lineup.arrange(game.bot(tmp_path))
    assert len(field.standing) == 2


def test_best_team_also_fights_where_nobody_can_be_dragged(game, world, tmp_path):
    """Auf den Feldern der Truhen ließ sich Hugin am 27.12.2026 vierzehnmal nicht nach hinten ziehen."""
    field = world()
    field.draggable = False
    bot = game.bot(tmp_path)
    story.need_full_team(bot, bot.look())
    assert set(field.standing) == set(BEST)
    assert field.standing["Antandra"] in FRONT


@pytest.mark.parametrize("drag", [True, False])
def test_prepare_anywhere(game, world, tmp_path, drag):
    field = world()
    assert lineup.prepare_anywhere(game.bot(tmp_path), drag=drag) == 5
    assert set(field.standing) == set(BEST)
    assert bool([s for s in field.swipes if s[1] < 1200]) is drag


def test_prepare_anywhere_keeps_the_old_team_without_a_scan(game, world, tmp_path, monkeypatch):
    field = world()
    monkeypatch.setattr(lineup.portraits, "load", lambda _folder: {})
    assert lineup.prepare_anywhere(game.bot(tmp_path)) == 5
    assert field.standing == OLD


def test_given_team_also_counts_without_automatic_teams(game, world, tmp_path):
    world()
    Given(game, {}, 5)
    bot = game.bot(tmp_path, team={"automatisch": False})
    story.need_full_team(bot, bot.look())
    assert game.taps == []


def test_only_free_places_are_filled_beside_given_heroes(game, world, tmp_path):
    world()
    field = Given(game, {}, 2)
    lineup.arrange(game.bot(tmp_path))
    assert set(field.standing) == set(BEST[:3])


def test_faction_with_few_ranked_heroes(world, game, tmp_path, monkeypatch):
    """Lightbearer: nur drei stehen in der Rangliste, den Rest füllt fill_unlocked auf (26.12.2026)."""
    field = world({})
    ranked = [entry(n, "S", f"Lightbearer {ROLES[n]}") for n in ("Silven", "Valen", "Lucius")]
    ranked += [entry(n, "S", f"Wilder {ROLES[n]}") for n in ("Hewynn", "Faramor")]
    monkeypatch.setattr(lineup.formation, "own_heroes", lambda _bot, _mode=STAGES: ("heute", ranked))
    lineup.arrange(game.bot(tmp_path), STAGES, "Lightbearer")
    assert set(field.standing) == {"Silven", "Valen", "Lucius"}
    field.toggle("Fay")
    taps = len(game.taps)
    lineup.arrange(game.bot(tmp_path), STAGES, "Lightbearer")  # steht schon, mit einem Helden mehr
    assert len(game.taps) == taps


def test_arena_also_works_without_dragging(game, world, tmp_path):
    """Scheiterte das Ziehen, brach die ganze Aufgabe ab (29.12.2026)."""
    field = world()
    field.draggable = False
    assert lineup.prepare(game.bot(tmp_path), STAGES) == {name.lower() for name in BEST}
    assert set(field.standing) == set(BEST)
