import json

import cv2
import numpy as np
import pytest

from afkbot import guide, team
from afkbot.errors import BotError, NotAvailable
from afkbot.guide import advisor, store
from afkbot.invest import Hero
from afkbot.tasks import TASKS, formation, portraits, roster
from afkbot.vision import Line, Screen

# Aufbau der Halle und Größen aus dem echten Spiel (22. und 23.12.2026)
HALL = [
    ("Resonance Level: 20", 530, 638), ("Hands of Resonance", 207, 695),
    ("Lvl. 22", 159, 960), ("+Lvl. 21", 341, 958), ("Resonance Heroes", 193, 1054),
    ("Lvl.20", 152, 1284), ("Lvl. 20", 319, 1285), ("Artifacts", 353, 1669), ("Equipment", 717, 1675),
]  # fmt: skip
PLACES = {
    "Valen": (136, 870, 0.88),
    "Koko": (340, 870, 0.88),
    "Fay": (136, 1208, 1.04),
    "Lenya": (300, 1208, 1.04),
}
IN_LIST = {"Fay": (115, 1290), "Valen": (285, 1290), "Lenya": (455, 1290), "Koko": (115, 1535)}
NAMES = [*PLACES, "Lucius"]


def face(name):
    """Ein eigenes Muster je Held, so groß wie in der Aufstellung."""
    random = np.random.default_rng(sum(map(ord, name)))
    return cv2.resize(random.integers(0, 255, (9, 8, 3), np.uint8), (140, 180), interpolation=cv2.INTER_CUBIC)


def put(image, name, x, y, scale=1.0):
    picture = cv2.resize(face(name), None, fx=1 / scale, fy=1 / scale, interpolation=cv2.INTER_AREA)
    h, w = picture.shape[:2]
    image[y - h // 2 : y - h // 2 + h, x - w // 2 : x - w // 2 + w] = picture


def hall_image(names=PLACES):
    image = np.zeros((1920, 1080, 3), np.uint8)
    for name in names:
        put(image, name, *PLACES[name])
    return image


def list_image(names=IN_LIST):
    image = np.full((1920, 1080, 3), 60, np.uint8)
    for name in names:
        put(image, name, *IN_LIST[name])
    return image


@pytest.fixture
def spiel(game, tmp_path):
    """Halle, Heldenbildschirme und Aufstellung mit gemalten Heldenbildern."""
    game.pictures = {"hall": hall_image(), "prep": list_image()}
    game.add("hall", HALL, {(x, y): name for name, (x, y, _) in PLACES.items()})
    for name in PLACES:
        game.add(name, [(name, 300, 100)])
    plain, back = game.screenshot, game.back
    game.screenshot = lambda: game.pictures.get(game.state, plain()) if not game.popup else plain()
    game.back = lambda: setattr(game, "state", "hall") if game.state in PLACES else back()
    return game


def learn(game, tmp_path):
    def open_hall():
        game.state = "hall"

    return portraits.learn(
        game.bot(tmp_path), open_hall, lambda: game.state if game.state in PLACES else None
    )


def test_every_picture_is_learned_once_under_its_name(spiel, tmp_path):
    assert learn(spiel, tmp_path) == 4
    assert set(portraits.load(tmp_path)) == {"valen", "koko", "fay", "lenya"}
    spiel.taps.clear()
    assert learn(spiel, tmp_path) == 0
    assert spiel.taps == []


def test_only_new_heroes_are_opened(spiel, tmp_path):
    spiel.pictures["hall"] = hall_image(["Valen", "Koko", "Fay"])
    assert learn(spiel, tmp_path) == 3
    spiel.pictures["hall"] = hall_image()
    spiel.taps.clear()
    assert learn(spiel, tmp_path) == 1
    assert spiel.taps == [("hall", 300, 1208)]


def test_unknown_layout_of_the_hall_is_left_alone():
    assert portraits.slots(Screen(hall_image(), [Line("Lvl. 22", 159, 960)])) == []


def test_heroes_are_found_in_the_formation(spiel, tmp_path):
    learn(spiel, tmp_path)
    found = portraits.find(list_image(), portraits.load(tmp_path))
    for name, (x, y) in IN_LIST.items():
        hit = found[store.key(name)]
        assert abs(hit.x - x) <= 5
        assert abs(hit.y - y) <= 5


def test_missing_and_selected_heroes_are_not_found(spiel, tmp_path):
    learn(spiel, tmp_path)
    image = list_image(["Fay", "Valen"])
    x, y = IN_LIST["Valen"]
    area = image[y - 90 : y + 90, x - 70 : x + 70]
    area[:] = cv2.addWeighted(area, 0.35, np.full_like(area, (60, 200, 60)), 0.65, 0)
    cv2.line(area, (30, 90), (60, 130), (255, 255, 255), 16)
    cv2.line(area, (60, 130), (115, 50), (255, 255, 255), 16)
    assert set(portraits.find(image, portraits.load(tmp_path))) == {"fay"}


def test_broken_picture_files_are_ignored(tmp_path):
    folder = tmp_path / portraits.FOLDER
    folder.mkdir()
    (folder / "leer.png").write_bytes(b"")
    (folder / "kaputt.png").write_bytes(b"kein Bild")
    assert portraits.load(tmp_path) == {}


def test_problem_with_pictures_does_not_spoil_the_scan(game, tmp_path, monkeypatch):
    def broken(*_args):
        raise BotError("weg")

    monkeypatch.setattr(roster.portraits, "learn", broken)
    bot = game.bot(tmp_path)
    roster._learn_pictures(bot, NAMES)
    assert bot.notes == ["Neue Heldenbilder konnte ich nicht speichern"]


# ---- Auswahl ----


def entry(name, tier, role, ascension="Elite"):
    return Hero(name, ascension, 0), tier, f"A-Level Wilder {role}"


def test_best_five_with_tank_and_support():
    own = [entry(f"M{i}", "S", "Mage") for i in range(5)]
    own += [entry("T2", "B", "Tank"), entry("T1", "A", "Tank"), entry("H", "C", "Support")]
    names = [h.name for h, _, _ in team.choose(own)]
    assert names == ["T1", "H", "M0", "M1", "M2"]


def test_higher_ascension_wins_within_a_tier():
    own = [
        entry("Neu", "S", "Mage"),
        entry("Alt", "S", "Mage", "Mythic+"),
        entry("Tief", "A", "Mage", "Supreme"),
    ]
    assert [h.name for h, _, _ in team.choose(own)] == ["Alt", "Neu", "Tief"]
    assert team.missing_roles(team.choose(own)) == ["Tank", "Support"]


# ---- Probelauf ----


@pytest.fixture
def ranked(spiel, tmp_path, monkeypatch):
    ranking = {"Valen": "S", "Koko": "S", "Fay": "A", "Lenya": "A", "Lucius": "B", "Rolan": "S"}
    kinds = {"Valen": "Warrior", "Koko": "Support", "Fay": "Support", "Lenya": "Rogue", "Lucius": "Tank"}
    data = {
        "stand": "2026-12-20",
        "helden": ranking,
        "arten": {n: f"A-Level Wilder {k}" for n, k in kinds.items()},
    }
    heroes = [{"name": n, "aufstieg": "Elite", "ex": 0} for n in NAMES]
    (tmp_path / store.ROSTER_FILE).write_text(json.dumps({"gescannt": 1, "helden": heroes}))

    def load(root, own, phase, wishes):
        scanned = store.load_roster(root)
        return guide.State(data, store.merge_heroes(scanned, [Hero("Rolan")]), scanned, advisor.Advice(), "")

    monkeypatch.setattr(formation.guide, "load", load)
    spiel.add("modes", [("AFK Stages", 500, 600)], {(500, 600): "stage"})
    spiel.add("stage", [("Resonating Hall", 540, 1840)], {(800, 1610): "prep"})
    spiel.add("prep", [("Auto Battle", 418, 1786), ("Battle", 850, 1789)],
              {(850, 1789): lambda: pytest.fail("Kampf gestartet!")})  # fmt: skip
    return spiel


def test_preview_names_the_team_but_touches_nothing(ranked, tmp_path):
    learn(ranked, tmp_path)
    ranked.state = "overview"
    ranked.taps.clear()
    bot = ranked.bot(tmp_path)
    TASKS["team_vorschau"][1](bot)
    text = "\n".join(bot.notes)
    assert (
        "Lucius (B, Tank), Koko (A, Support), Valen (S, Warrior), Fay (A, Support), Lenya (A, Rogue)" in text
    )
    assert "Rolan" not in text  # nur in den Einstellungen, nicht im Spiel gesehen
    assert "4 von 5" in text
    assert "Nicht gefunden: Lucius" in text
    assert [t for t in ranked.taps if t[0] == "prep"] == []
    assert ranked.state == "overview"


def test_preview_needs_scan_and_pictures(ranked, tmp_path):
    with pytest.raises(NotAvailable, match="Heldenbilder"):
        TASKS["team_vorschau"][1](ranked.bot(tmp_path))
    (tmp_path / store.ROSTER_FILE).unlink()
    with pytest.raises(NotAvailable, match="Helden-Scan"):
        TASKS["team_vorschau"][1](ranked.bot(tmp_path))


# ---- Lange Halle mit Wischen ----

OLD_ROWS = ["Valen", "Koko", "Fay", "Lenya"]
MORE = ["Evie", "Callan", "Odie", "Kazim", "Daimon", "Cecia", "Aurora", "Silven"]


@pytest.fixture(params=[True, False], ids=["bleibt_stehen", "springt_nach_oben"])
def long_hall(spiel, request):  # noqa: C901
    """Die Halle hat noch vier Reihen mit je zwei Helden. Nach einem Helden kann sie oben beginnen."""
    spiel.shift = 0
    places = {**PLACES}
    for i, name in enumerate(MORE):
        places[name] = ((136, 300)[i % 2], 1452 + 244 * (i // 2), 1.04)
    end = 700

    def texts():
        rows = [(t, x, y - spiel.shift) for t, x, y in HALL[:7] if y - spiel.shift > 660 or y < 660]
        rows += [
            ("Lvl. 20", x + 10, y + 77 - spiel.shift)
            for n, (x, y, _) in places.items()
            if n in MORE and y + 77 - spiel.shift < 1640
        ]
        return [*rows, *HALL[-2:]]

    def image():
        tall = np.zeros((3200, 1080, 3), np.uint8)
        for name, (x, y, scale) in places.items():
            put(tall, name, x, y, scale)
        picture = np.zeros((1920, 1080, 3), np.uint8)
        picture[660:1640] = tall[660 + spiel.shift : 1640 + spiel.shift]
        return picture

    def tap(x, y):
        plain_tap(x, y)
        if spiel.state == "hall":
            hit = [n for n, (a, b, _) in places.items() if abs(a - x) < 60 and abs(b - spiel.shift - y) < 60]
            if hit:
                spiel.state = hit[0]

    def swipe(x1, y1, x2, y2, _ms):
        assert x1 == x2
        assert all(abs(x1 - x) > 60 for x, _, _ in places.values() if x != 136 and x != 340)
        spiel.shift = min(max(spiel.shift + y1 - y2, 0), end)

    def back():
        spiel.state = "hall"
        if not request.param:
            spiel.shift = 0

    plain_tap, plain_shot = spiel.tap, spiel.screenshot
    spiel.screens["hall"]["actions"] = {}
    spiel.screens["hall"]["texts"] = texts
    for name in MORE:
        spiel.add(name, [(name, 300, 100)])
    spiel.screenshot = lambda: image() if spiel.state == "hall" else plain_shot()
    spiel.tap, spiel.swipe, spiel.back = tap, swipe, back
    return spiel


def test_heroes_further_down_the_hall_are_learned_too(long_hall, tmp_path):
    def open_hall():
        long_hall.state, long_hall.shift = "hall", 0

    everyone = {*OLD_ROWS, *MORE}
    read_name = lambda: long_hall.state if long_hall.state in everyone else None  # noqa: E731
    assert portraits.learn(long_hall.bot(tmp_path), open_hall, read_name) == len(everyone)
    assert set(portraits.load(tmp_path)) == {name.lower() for name in everyone}
    for name, picture in portraits.load(tmp_path).items():
        right = next(n for n in everyone if n.lower() == name)
        assert portraits._best(face(right), picture).score > 0.95  # das richtige Bild zum Namen


def test_hero_that_does_not_open_does_not_throw_him_out_of_the_hall(long_hall, tmp_path):
    """Er drückte trotzdem "Zurück", verließ die Halle und begann jedes Mal oben (28.12.2026)."""
    stuck, tap, back = MORE[1], long_hall.tap, long_hall.back
    opened = []

    def touch(x, y):
        tap(x, y)
        if long_hall.state == stuck:
            long_hall.state = "hall"

    def leave():
        assert long_hall.state != "hall", "Halle verlassen"
        back()

    def open_hall():
        opened.append(1)
        long_hall.state, long_hall.shift = "hall", 0

    long_hall.tap, long_hall.back = touch, leave
    everyone = {*OLD_ROWS, *MORE} - {stuck}
    read_name = lambda: long_hall.state if long_hall.state in everyone else None  # noqa: E731
    assert portraits.learn(long_hall.bot(tmp_path), open_hall, read_name) == len(everyone)
    assert len(opened) == 1


@pytest.mark.parametrize(
    ("factions", "expected"),
    [
        ("Wilder Wilder Mauler Graveborn Lightbearer", 0),
        ("Wilder Wilder Wilder Graveborn Mauler", 0.10),
        ("Wilder Wilder Wilder Graveborn Graveborn", 0.14),
        ("Wilder Wilder Wilder Graveborn Celestial", 0.18),
        ("Wilder Wilder Mauler Graveborn Hypogean", 0.10),
        ("Wilder Wilder Wilder Wilder Dimensional", 0.18),
        ("Wilder Wilder Wilder Celestial Hypogean", 0.22),
    ],
)
def test_faction_bonus(factions, expected):
    heroes = [(Hero(f"H{i}", "Epic", 0), "A", f"A-Level {f} Mage") for i, f in enumerate(factions.split())]
    assert team.bonus(heroes) == expected


def test_bonus_team_has_a_tank_and_a_support():
    heroes = [(Hero(f"{f}{r}{i}", "Epic", 0), "A", f"A-Level {f} {r}")
              for f in ("Wilder", "Mauler")
              for i, r in enumerate(("Tank", "Support", "Mage", "Rogue", "Mage"))]  # fmt: skip
    chosen = team.with_bonus(heroes)
    assert team.bonus(chosen) == 0.22
    assert {"Tank", "Support"} < {team.role(e) for e in chosen}
    other = team.with_bonus(heroes, unlike=chosen)
    assert sum(e in chosen for e in other) <= 3
    assert not team.with_bonus([e for e in heroes if team.role(e) != "Support"])
