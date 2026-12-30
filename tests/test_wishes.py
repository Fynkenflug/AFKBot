"""Wunschliste einstellen. Aufbau und Plätze aus den Bildern vom 30.12.2026, die Gesichter sind gemalt."""

import cv2
import numpy as np
import pytest

from afkbot import guide
from afkbot.guide import faces, store, wishlist
from afkbot.tasks import TASKS, wishes

FACTIONS = list(wishlist.FACTIONS)
START = {
    "Lightbearer": ["Gwyneth", "Peggy", "Evie", "Silven"],
    "Mauler": ["Galahad", "Hepler", "Kordan", "Kazim"],
    "Wilder": ["Lily May", "Solise", "Thador", "Faramor"],
    "Graveborn": ["Shemira", "Daimon", "Shadewing", "Bonnie"],
}
# Ohne eigene Helden und ohne Rangliste. Rowan, Zandrok, Ludovic, Thoran, Tilaya und Callan lohnen sich mit einer Kopie.
BEST = {
    "Lightbearer": ["Gwyneth", "Rowan", "Hugin", "Silven"],
    "Mauler": ["Galahad", "Zandrok", "Kordan", "Kruger"],
    "Wilder": ["Velara", "Solise", "Tilaya", "Faramor"],
    "Graveborn": ["Ludovic", "Thoran", "Shadewing", "Callan"],
}


def card(name, width, height):
    """Eine Karte, auf der faces.py den Helden erkennt."""
    values = faces.KNOWN[name]
    gray = np.clip(128 + 45 * values / values.std(), 0, 255).astype(np.uint8)
    left, top, right, bottom = faces.FACE
    image = np.full((height, width, 3), 90, np.uint8)
    y1, y2, x1, x2 = round(top * height), round(bottom * height), round(left * width), round(right * width)
    face = cv2.resize(gray, (x2 - x1, y2 - y1), interpolation=cv2.INTER_NEAREST)
    image[y1:y2, x1:x2] = face[:, :, None]
    return image


class List:
    def __init__(self, game, missing=()):
        self.game, self.rows, self.saved = game, {f: list(r) for f, r in START.items()}, None
        self.missing, self.spot, self.scroll, self.up, self.works = set(missing), None, 0, 0, True
        game.add("list", [], {})
        game.state = "list"
        plain, leave = game.screenshot, game.back
        game.screenshot = lambda: self.paint(plain())
        game.read = lambda image, read=game.read: read(image)
        game.screens["list"]["texts"] = self.texts
        game.tap, game.swipe = self.tap, self.swipe
        game.back = lambda: self.close() if game.state == "list" else leave()

    def close(self):
        if self.spot:
            self.spot, self.rows = None, {f: list(r) for f, r in (self.saved or START).items()}
        else:
            self.game.state = "tavern"
            self.game.add("tavern", [("Wish List", 880, 190)])

    def label(self, faction):
        i = FACTIONS.index(faction)
        if not self.spot:
            return 635 + 236 * i
        return 376 + 238 * i - self.up

    def options(self):
        faction, spot = self.spot
        names = wishlist.FACTIONS[faction][wishes.LEVELS[spot]].split(",")
        return [n for n in names if n not in self.missing]

    def tiles(self):
        for i, name in enumerate(self.options()):
            row, column = divmod(i, 6)
            yield name, round(35.5 + 172.3 * column), 1230 + 279 * row - self.scroll

    def texts(self):
        lines = [("ero Wish List", 433, 135 if self.spot else 388)]
        for faction in FACTIONS:
            if (y := self.label(faction)) > 200 and y < (1120 if self.spot else 1900):
                lines.append((faction, 160, y))
        if not self.spot:
            return [*lines, ("Tap to close", 540, 1813)]
        lines.append(("Selecting...", 143, self.label(self.spot[0]) + 169))
        lines += [("Not Owned", x + 73, y + 229) for _, x, y in self.tiles() if 1228 < y + 229 < 1690]
        return [*lines, (f"Please select the following{wishes.LEVELS[self.spot[1]]}-Level hero.", 535, 1209),
                ("Save", 633, 1798)]  # fmt: skip

    def slots(self, faction):
        chosen = self.spot and self.spot[0] == faction
        left, step, width, height, above = wishes.SELECTED_ROW if chosen else wishes.ROW
        for i, name in enumerate(self.rows[faction]):
            yield i, name, round(left + step * i), self.label(faction) - above, width, height

    def paint(self, image):
        if self.game.state != "list" or self.game.popup:
            return image
        for faction in FACTIONS:
            for _, name, x, y, width, height in self.slots(faction):
                if 0 < y < 1900 - height:
                    image[y : y + height, x : x + width] = card(name, width, height)
        if self.spot:
            image[1130:] = 230
            for name, x, y in self.tiles():
                top, bottom = max(y, 1228), min(y + 210, 1684)
                if top < bottom:
                    image[top:bottom, x : x + 150] = card(name, 150, 210)[top - y : bottom - y]
        return image

    def tap(self, x, y):
        self.game.taps.append((self.game.state, x, y))
        if self.game.state != "list":
            return
        if self.spot and abs(x - 633) < 200 and abs(y - 1798) < 60:
            self.saved, self.spot = {f: list(r) for f, r in self.rows.items()}, None
            return
        if self.spot and y > 1228:
            for name, left, top in self.tiles():
                if left < x < left + 150 and top < y < top + 210 and self.works:
                    self.rows[self.spot[0]][self.spot[1]] = name
            return
        if not self.spot and y > 1700:
            self.close()
            return
        for faction in FACTIONS:
            for i, _, left, top, width, height in self.slots(faction):
                if left < x < left + width and top < y < top + height:
                    self.spot, self.scroll = (faction, i), 0
                    return

    def swipe(self, _x1, y1, _x2, y2, _ms):
        if self.spot and y1 > 1228:
            rows = (len(self.options()) + 5) // 6
            self.scroll = min(max(self.scroll + y1 - y2, 0), max(0, 279 * rows - 300))
        elif self.spot:
            self.up = min(max(self.up + y1 - y2, 0), 260)


@pytest.fixture
def no_guide(monkeypatch):
    def load(*_a, **_k):
        raise guide.GuideError("aus")

    monkeypatch.setattr(store, "refresh", load)


def run(game, tmp_path, **config):
    bot = game.bot(tmp_path, guide=config)
    wishes.update(bot)
    return bot


def test_every_known_face_is_told_apart():
    assert all(faces.name_of(card(name, 119, 168)) == name for name in faces.KNOWN)
    assert faces.name_of(np.full((168, 119, 3), 90, np.uint8)) is None
    listed = {
        n for levels in wishlist.FACTIONS.values() for names in levels.values() for n in names.split(",")
    }
    assert listed <= set(faces.KNOWN)


def test_better_heroes_replace_the_preselected_ones(game, tmp_path, no_guide):
    """Fynkenflug, 30.12.2026: Es sind schon Helden ausgewählt, sie müssen ausgetauscht werden."""
    page = List(game)
    bot = run(game, tmp_path)
    assert {f: set(r) for f, r in page.saved.items()} == {f: set(r) for f, r in BEST.items()}
    assert [page.saved[f][2:] and set(page.saved[f][:2]) for f in FACTIONS] == [
        set(BEST[f][:2]) for f in FACTIONS
    ]
    assert bot.notes[0].startswith("Wunschliste geändert: Rowan statt Peggy")
    assert game.state == "tavern"
    assert not wishes.due(tmp_path)


def test_nothing_is_saved_when_the_list_is_fine(game, tmp_path, no_guide):
    page = List(game)
    page.rows = {f: list(r) for f, r in BEST.items()}
    assert run(game, tmp_path).notes == []
    assert page.saved is None
    assert len(game.taps) == 1  # nur "Tap to close"


def test_missing_heroes_make_room_for_the_next(game, tmp_path, no_guide):
    page = List(game, missing=["Rowan", "Ludovic", "Hugin"])
    run(game, tmp_path)
    assert set(page.saved["Lightbearer"][:2]) == {"Gwyneth", "Cyran"}
    assert set(page.saved["Lightbearer"][2:]) == {"Silven", "Evie"}
    assert set(page.saved["Graveborn"][:2]) == {"Thoran", "Senea"}


def test_own_wishes_come_first(game, tmp_path, no_guide):
    page = List(game)
    run(game, tmp_path, ziele=["Vala"])
    assert "Vala" in page.saved["Lightbearer"][:2]


def test_finished_hero_is_replaced(game, tmp_path, no_guide):
    page = List(game)
    page.rows = {f: list(r) for f, r in BEST.items()}
    run(game, tmp_path, helden=["Rowan, Supreme+"])
    assert page.saved["Lightbearer"][:2] == ["Gwyneth", "Cyran"]


def test_nothing_is_saved_if_a_tap_does_not_work(game, tmp_path, no_guide):
    page = List(game)
    page.works = False
    bot = run(game, tmp_path)
    assert page.saved is None
    assert "nicht geändert" in bot.notes[0]
    assert game.state == "tavern"


def test_unknown_face_stops_everything(game, tmp_path, no_guide, monkeypatch):
    page = List(game)
    known = {n: v for n, v in faces.KNOWN.items() if n != "Kazim"}
    drawn = {n: card(n, 119, 168) for n in faces.KNOWN}
    monkeypatch.setitem(globals(), "card", lambda n, w, h: cv2.resize(drawn[n], (w, h)))
    monkeypatch.setattr(faces, "KNOWN", known)
    assert "nicht geändert" in run(game, tmp_path).notes[0]
    assert (page.saved, page.spot) == (None, None)


def test_list_is_checked_again_when_the_own_heroes_change(game, tmp_path, no_guide):
    """Ist die eine Kopie von Rowan da, soll gleich der nächste auf die Liste und nicht erst morgen."""
    List(game)
    run(game, tmp_path)
    assert not wishes.due(tmp_path)
    hero = {"name": "Rowan", "aufstieg": "Epic", "ex": 0}
    store.write_json(tmp_path / store.ROSTER_FILE, {"gescannt": 1.0, "helden": [hero]})
    assert wishes.due(tmp_path)


def test_next_change():
    order = ["A", "B", "C", "D"]
    assert wishes.next_change(["C", "D"], order, set()) == ("D", "A")
    assert wishes.next_change(["A", "D"], order, {"B"}) == ("D", "C")
    assert wishes.next_change(["B", "A"], order, set()) is None
    assert wishes.next_change(["fertig", "A"], order, set()) == ("fertig", "B")


def test_task_exists():
    assert "wunschliste" in TASKS
