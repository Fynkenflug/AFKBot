import json

import pytest

from afkbot import guide
from afkbot.errors import BotError
from afkbot.guide import store, web
from afkbot.invest import Hero
from afkbot.tasks import roster
from afkbot.vision import Line

NAMES = [
    "Rolan",
    "Gunnar",
    "Fay",
    "Nara",
    "Elijah & Lailah",
    "Rowan",
    "Tasi",
    "Faramor",
    "Chippy",
    "Hammie",
    "Smokey & Meerky",
]


def lines(*texts):
    return [Line(t, 300, 40 + 60 * i) for i, t in enumerate(texts)]


@pytest.mark.parametrize(("texts", "name"), [
    (["Iron Doom", "Gunnar"], "Gunnar"),
    (["Elijah&Lailah"], "Elijah & Lailah"),
    (["Gunnor"], "Gunnar"),
    (["Fay"], "Fay"),
    (["Fayette Store"], None),
    (["Fantasy Tasting"], None),
    (["Shop", "Purchase"], None),
    ([], None),
])  # fmt: skip
def test_match_name(texts, name):
    assert roster.match_name(lines(*texts), NAMES) == name


def test_name_split_by_its_ornaments():
    """Der Heldenbildschirm von Hewynn wurde als "Hewy" und "nn" gelesen (22.12.2026)."""
    parts = [Line("Hewy", 266, 107), Line("nn", 635, 116), Line("Affinity", 1335, 116)]
    assert roster.match_name(parts, ["Hewynn", "Fay"]) == "Hewynn"
    assert roster.match_name([Line("Hewy", 266, 107), Line("nn", 635, 300)], ["Hewynn"]) is None
    assert roster.match_name(parts, ["Fay"]) is None


@pytest.mark.parametrize(("text", "rank"), [
    ("Mythic+", "Mythic+"), ("Mythic +", "Mythic+"), ("Mvthic", "Mythic"), ("SUPREME+", "Supreme+"),
    ("Suprem", "Supreme"), ("Paragon2", "Paragon 2"), ("Legendary+", "Legendary+"), ("Epic", "Epic"), ("??", None),
])  # fmt: skip
def test_match_rank(text, rank):
    assert roster.match_rank(text) == rank


def test_name_is_read_from_the_whole_screen_if_the_crop_fails(game, tmp_path):
    """Auf dem PC blieb Hewynn im Ausschnitt unlesbar, im ganzen Bild stand der Name (23.12.2026)."""
    whole = [Line("Tender Leaf", 228, 38), Line("Hewynn", 318, 109), Line("Fay", 540, 900)]

    def read(image):
        return whole if image.shape[:2] == (1920, 1080) else []

    game.read = read
    bot = game.bot(tmp_path)
    assert roster.read_hero(bot, game.screenshot(), ["Hewynn", "Fay"])["name"] == "Hewynn"
    assert roster.read_hero(bot, game.screenshot(), ["Fay"]) is None


def test_match_ex():
    assert roster.match_ex("Iron Doom +15", "Supreme") == 15
    assert roster.match_ex("ATK +35%", "Supreme") is None
    assert roster.match_ex("Lv. 240", "Supreme+") is None
    assert roster.match_ex("+7", "Legendary") == 0


@pytest.fixture
def hall(game, tmp_path, monkeypatch):
    """Heldenbildschirme, durch die man mit dem Pfeil rechts blättert."""
    game.screens["overview"]["actions"][(620, 1830)] = "hall"
    game.add("hall", [("Artifacts", 700, 1660), ("Equipment", 940, 1660)], {(130, 1050): "hero"})
    game.add(
        "hero", [], {(1045, 1080): lambda: setattr(game, "index", min(game.index + 1, len(game.heroes) - 1))}
    )
    game.index = 0
    game.heroes = [("Rolan", "Supreme+", "+10"), ("Iron Doom Gunnar", "Mythic+", "+5"),
                   ("Fay", "Epic", ""), ("Chippy", "", "")]  # fmt: skip
    store.write_json(tmp_path / store.NAMES_FILE, {"geladen": 9e12, "namen": NAMES})
    monkeypatch.setattr(store.time, "time", lambda: 9e12)
    monkeypatch.setattr(store.hero_names, "__defaults__", (None, lambda: 9e12))
    full = game.read
    sizes = {(400, 1680): 0, (660, 500): 1, (750, 1320): 2}

    def read(image):
        part = sizes.get(image.shape[:2])
        if part is None:
            return full(image)
        text = game.heroes[game.index][part] if game.state == "hero" else ""
        return [Line(text, 100, 50)] if text else []

    game.read = read
    return game


def result(tmp_path):
    return [(h["name"], h["aufstieg"], h["ex"]) for h in store.load_roster(tmp_path)["helden"]]


def test_scan_reads_all_heroes_and_only_flips(hall, tmp_path):
    roster.scan(hall.bot(tmp_path))
    assert result(tmp_path) == [("Rolan", "Supreme+", 10), ("Gunnar", "Mythic+", 5), ("Fay", "Epic", 0)]
    assert {(x, y) for s, x, y in hall.taps if s == "hero"} == {roster.NEXT_HERO}


def test_scan_goes_on_after_companions(hall, tmp_path):
    """Hammie und Chippy standen unter den Haupthelden, der Scan fand nur Valen (29.12.2026)."""
    hall.heroes[1:1] = [("Hammie", "", ""), ("Chippy", "", "")]
    del hall.heroes[-1]
    roster.scan(hall.bot(tmp_path))
    assert [name for name, *_ in result(tmp_path)] == ["Rolan", "Gunnar", "Fay"]


def test_scan_ends_without_marker(hall, tmp_path):
    hall.heroes.pop()
    roster.scan(hall.bot(tmp_path))
    assert len(result(tmp_path)) == 3


def test_unreadable_heroes_stop_scan_but_keep_result(hall, tmp_path):
    hall.heroes[2:] = [("???", "", "")] * 5
    roster.scan(hall.bot(tmp_path))
    assert len(result(tmp_path)) == 2


def test_bad_scan_keeps_old_list(hall, tmp_path):
    old = {
        "gescannt": 1,
        "stand": "x",
        "helden": [{"name": n, "aufstieg": None, "ex": None} for n in "abcdefgh"],
    }
    store.write_json(tmp_path / store.ROSTER_FILE, old)
    with pytest.raises(BotError, match="alte Liste"):
        roster.scan(hall.bot(tmp_path))
    assert store.load_roster(tmp_path) == old


def test_config_overrides_scan():
    scan = {
        "helden": [
            {"name": "Rolan", "aufstieg": "Supreme", "ex": 10},
            {"name": "Fay", "aufstieg": "Epic", "ex": 0},
        ]
    }
    merged = store.merge_heroes(scan, [Hero("rolan", "Supreme+"), Hero("Nara")])
    assert merged == [Hero("rolan", "Supreme+", 10), Hero("Fay", "Epic", 0), Hero("Nara")]


def test_broken_roster_file_is_ignored(tmp_path):
    for text in (
        "kaputt",
        "[]",
        json.dumps({"gescannt": 1, "helden": [{"name": "x", "aufstieg": "Gott", "ex": 1}]}),
    ):
        (tmp_path / store.ROSTER_FILE).write_text(text)
        assert store.load_roster(tmp_path) == {}


def test_parse_names():
    html = "".join(
        f'<a aria-label="Held {i}" href="/afk-journey/characters/held-{i}">x</a>' * 2 for i in range(30)
    )
    html += '<a aria-label="Smokey &amp; Meerky" href="/afk-journey/characters/smokey-meerky">x</a>'
    names = web.parse_names(html + '<a aria-label="Menü" href="/x">')
    assert len(names) == 31
    assert "Smokey & Meerky" in names
    with pytest.raises(guide.GuideError):
        web.parse_names("<html>")


# So liest die Texterkennung die Resonating Hall eines neuen Kontos (22.12.2026).
NEW_HALL = [
    ("Resonating Hall", 259, 66), ("Power", 132, 157), ("Resonance Level: 20", 530, 638),
    ("Hands of Resonance", 207, 695), ("Lvl. 22", 159, 960), ("+Lvl. 21", 341, 958), ("Lvl. 20", 564, 959),
    ("Resonance Heroes", 193, 1054), ("Lvl.20", 152, 1284), ("Lvl. 20", 319, 1285),
    ("Artifacts", 353, 1669), ("Equipment", 717, 1675),
]  # fmt: skip


def test_scan_starts_at_the_first_picture_of_new_accounts(hall, tmp_path):
    hall.add("hall", NEW_HALL, {(159, 870): "hero"})
    roster.scan(hall.bot(tmp_path))
    assert len(result(tmp_path)) == 3
    assert [t for t in hall.taps if t[0] == "hall"] == [("hall", 159, 870)]
