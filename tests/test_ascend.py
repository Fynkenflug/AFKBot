import pytest

from afkbot import guide
from afkbot.errors import BotError, NotAvailable
from afkbot.guide import advisor, store
from afkbot.invest import Hero, Step
from afkbot.tasks import TASKS, ascend, roster
from afkbot.vision import Line

STEP = Step(Hero("Gunnar", "Mythic+", 5), "Supreme+", "Supreme", 2, 0, "")


@pytest.fixture
def hall(game, monkeypatch):
    """Heldenbildschirme mit dem Knopf "Ascend", der ein Fenster öffnet."""
    game.heroes = [("Rolan", "Supreme+"), ("Gunnar", "Mythic+"), ("Fay", "Epic"), ("Chippy", "")]
    game.index = 0
    game.advice = advisor.Advice(STEP, "Mid Game")
    game.screens["overview"]["actions"][(620, 1830)] = "hall"
    game.add("hall", [("Artifacts", 700, 1660), ("Equipment", 940, 1660)], {(130, 1050): "hero"})

    def flip():
        game.index = min(game.index + 1, len(game.heroes) - 1)

    game.add("hero", [("Ascend", 350, 1830)], {roster.NEXT_HERO: flip, (350, 1830): "panel"})
    game.add("panel", [("Mythic+", 300, 900), ("Supreme", 780, 900), ("Ascend", 540, 1780)],
             {(540, 1780): lambda: pytest.fail("Der Aufstieg wurde bestätigt!")})  # fmt: skip
    names = [name for name, _ in game.heroes]
    monkeypatch.setattr(store, "hero_names", lambda _root: names)
    monkeypatch.setattr(guide, "load", lambda *_a, **_k: guide.State({}, [], {}, game.advice, ""))
    full, parts = game.read, {(400, 1680): 0, (660, 500): 1}

    def read(image):
        if image.shape[:2] == (1920, 1080):
            return full(image)
        part = parts.get(image.shape[:2])
        text = game.heroes[game.index][part] if part is not None and game.state == "hero" else ""
        return [Line(text, 100, 50)] if text else []

    game.read = read
    return game


def run(game, tmp_path):
    bot = game.bot(tmp_path)
    TASKS["aufstieg_vorschau"][1](bot)
    return bot.notes


def test_looks_at_panel_but_never_confirms(hall, tmp_path):
    notes = run(hall, tmp_path)
    assert notes[:2] == ["Gunnar: Mythic+ -> Supreme, laut Guide 2 weitere Kopien", "Das Fenster passt dazu"]
    assert notes[2].startswith("Bestätigen würde er: nein")
    assert [t for t in hall.taps if t[0] == "panel"] == []
    assert hall.state == "overview"
    assert list((tmp_path / "debug").glob("*aufstieg_vorschau.png"))


def test_no_advice_does_not_touch_the_game(hall, tmp_path):
    hall.advice = advisor.Advice(doubts=["Der Scan fehlt."])
    assert run(hall, tmp_path) == ["Kein Vorschlag: Der Scan fehlt."]
    assert hall.taps == []


@pytest.mark.parametrize("rank", ["Mythic", "Supreme", ""])
def test_changed_rank_stops(hall, tmp_path, rank):
    hall.heroes[1] = ("Gunnar", rank)
    with pytest.raises(BotError, match="neu scannen"):
        run(hall, tmp_path)
    assert (350, 1830) not in [(x, y) for _, x, y in hall.taps]


def test_missing_hero_or_button(hall, tmp_path):
    hall.screens["hero"]["texts"] = []
    with pytest.raises(NotAvailable, match="Ascend"):
        run(hall, tmp_path)
    hall.state, hall.index = "overview", 0
    hall.heroes.pop(1)
    with pytest.raises(BotError, match="nicht gefunden"):
        run(hall, tmp_path)


def test_unexpected_panel_is_reported(hall, tmp_path):
    hall.add("panel", [("Something", 300, 900)])
    assert "nicht lesbar" in run(hall, tmp_path)[1]
    hall.state, hall.index = "overview", 0
    hall.screens["hero"]["actions"][(350, 1830)] = lambda: hall.ask("Ascend this hero now?")
    with pytest.raises(BotError, match="Popup"):
        run(hall, tmp_path)
    assert hall.confirmed == []


def test_not_part_of_the_standard_run():
    from afkbot.config import DEFAULTS

    assert "aufstieg_vorschau" not in DEFAULTS["ablauf"]["aufgaben"]
    assert ascend.preview is TASKS["aufstieg_vorschau"][1]


# ---- Wirklich aufsteigen ----

THADOR = Step(Hero("Thador", "Elite+", 0), "Epic", "Epic", 3, 0, "")
# Texte und Plätze aus dem echten Fenster (23.12.2026), dort allerdings mit "1/3"
WINDOW = {
    "title": ("ero Ascension", 405, 132), "now": ("Elite+", 354, 1306), "next": ("Epic", 720, 1312),
    "stats": ("Basic Stats", 539, 1397), "button": ("Ascend", 626, 1771), "amount": ("3/3", 656, 1828),
}  # fmt: skip


@pytest.fixture
def ready(hall, tmp_path, monkeypatch):
    """Thador kann aufsteigen."""
    hall.heroes[1] = ("Thador", "Elite+")
    names = [name for name, _ in hall.heroes]
    monkeypatch.setattr(store, "hero_names", lambda _root: names)
    hall.advice = advisor.Advice(THADOR, "Early Game", steps=[THADOR])
    hall.tiers = {"Thador": "S"}
    monkeypatch.setattr(
        guide, "load", lambda *_a, **_k: guide.State({"helden": hall.tiers}, [], {}, hall.advice, "")
    )
    hall.window, hall.grey, hall.ascended = dict(WINDOW), False, 0

    def ascend_now():
        hall.ascended += 1
        hall.heroes[1] = ("Thador", "Epic")
        hall.state = "hero"

    hall.add("panel", [], {(626, 1771): ascend_now})
    hall.screens["panel"]["texts"] = lambda: list(hall.window.values())
    plain = hall.screenshot

    def screenshot():
        image = plain()
        if hall.state == "panel" and not hall.grey and not hall.popup:
            image[1735:1805, 480:780] = (60, 190, 90)
        return image

    hall.screenshot = screenshot
    # Die Halle beginnt jedes Mal wieder beim ersten Helden.
    hall.screens["hall"]["actions"][(130, 1050)] = lambda: (
        setattr(hall, "index", 0),
        setattr(hall, "state", "hero"),
    )
    return hall


def go(game, tmp_path, automatic=True):
    bot = game.bot(tmp_path, aufstieg={"automatisch": automatic})
    TASKS["aufstieg"][1](bot)
    return "\n".join(bot.notes)


def test_can_be_switched_off(ready, tmp_path):
    with pytest.raises(NotAvailable, match="ausgeschaltet"):
        go(ready, tmp_path, automatic=False)
    assert ready.taps == []


def test_ascends_and_checks_the_result(ready, tmp_path):
    thador = {"name": "Thador", "aufstieg": "Elite+", "ex": 0, "gleich_gelesen": 4}
    data = {"gescannt": 1.0, "vollstaendig": True, "helden": [thador]}
    store.write_json(tmp_path / store.ROSTER_FILE, data)
    text = go(ready, tmp_path)
    assert "Thador ist aufgestiegen: Elite+ -> Epic" in text
    assert "1 Aufstiege geschafft" in text
    assert ready.ascended == 1
    assert ready.state == "overview"
    hero = store.load_roster(tmp_path)["helden"][0]
    assert (hero["aufstieg"], hero["gleich_gelesen"]) == ("Epic", 1)
    # Der Scan wird im Test nicht neu ausgewertet, der alte Vorschlag passt also nicht mehr.
    assert "0 Aufstiege geschafft" in go(ready, tmp_path)
    assert ready.ascended == 1


def test_goes_on_to_the_next_hero_if_copies_are_missing(ready, tmp_path):
    rolan = Step(Hero("Rolan", "Supreme+"), "Paragon 1", "Paragon 1", 4, 0, "")
    ready.tiers["Rolan"] = "S"
    ready.advice = advisor.Advice(rolan, "Early Game", steps=[rolan, THADOR])
    plain = [("Ascend", 350, 1830)]
    ready.screens["hero"]["texts"] = lambda: [*plain, ("0/4" if ready.index == 0 else "3/3", 380, 1880)]
    assert "1 Aufstiege geschafft" in go(ready, tmp_path)
    assert [t for t in ready.taps if t[0] == "hero" and t[1:] == (350, 1830)] == [("hero", 350, 1830)]


def test_doubts_mean_no_ascension(ready, tmp_path):
    ready.advice = advisor.Advice(doubts=["Der Scan fehlt."])
    assert go(ready, tmp_path) == "Kein Aufstieg: Der Scan fehlt."
    assert ready.taps == []


def test_rank_in_the_game_must_match_the_scan(ready, tmp_path):
    ready.heroes[1] = ("Thador", "Mythic")
    assert "0 Aufstiege geschafft" in go(ready, tmp_path)
    assert not any(t[0] == "panel" for t in ready.taps)


@pytest.mark.parametrize(
    ("part", "text", "reason"),
    [
        ("amount", "1/3", "erst 1 von 3"),
        ("amount", "5/5", "verlangt 5 Kopien"),
        ("amount", "viele", "0 Mengenangaben"),
        ("stats", "20/60", "2 Mengenangaben"),
        ("next", "Mythic", "nicht genau"),
        ("now", "Epic", "nicht genau"),
        ("title", "Hero Shop", "nicht das Aufstiegsfenster"),
        ("button", "Exchange", "kein Knopf"),
        ("stats", "$4.99", ""),
    ],
)
def test_any_difference_in_the_window_stops(ready, tmp_path, part, text, reason):
    x, y = WINDOW[part][1:]
    ready.window[part] = (text, x, 1700 if "$" in text else y + (30 if part == "stats" else 0))
    try:
        assert reason in go(ready, tmp_path)
    except BotError:
        assert not reason
    assert ready.ascended == 0
    assert ready.state == "overview"


def test_grey_button_and_acorns_stop(ready, tmp_path):
    ready.grey = True
    assert "Knopf ist grau" in go(ready, tmp_path)
    ready.grey = False
    ready.state = "overview"
    step = Step(THADOR.hero, "Epic", "Epic", 3, 20, "")
    ready.advice = advisor.Advice(step, "Early Game", steps=[step])
    assert "nicht nur Kopien" in go(ready, tmp_path)
    assert ready.ascended == 0


def test_only_heroes_at_the_top_of_the_ranking(ready, tmp_path):
    ready.tiers["Thador"] = "B"
    assert go(ready, tmp_path) == ""
    assert ready.taps == []


def test_question_or_missing_result_locks_until_someone_looked(ready, tmp_path):
    ready.screens["panel"]["actions"][(626, 1771)] = lambda: ready.ask("Use 50 to ascend?")
    with pytest.raises(BotError, match="Rückfrage"):
        go(ready, tmp_path)
    assert ready.confirmed == []
    with pytest.raises(NotAvailable, match="ungeklärt"):
        go(ready, tmp_path)
    (tmp_path / ascend.LOG_FILE).write_text("kaputt")
    with pytest.raises(NotAvailable, match="nicht lesbar"):
        go(ready, tmp_path)


def test_tap_without_effect_is_not_reported_as_success(ready, tmp_path):
    ready.screens["panel"]["actions"][(626, 1771)] = lambda: None
    with pytest.raises(BotError):
        go(ready, tmp_path)
    with pytest.raises(NotAvailable, match="ungeklärt"):
        go(ready, tmp_path)


def test_preview_says_whether_it_would_confirm(ready, tmp_path):
    assert run(ready, tmp_path)[-1] == "Bestätigen würde er: ja"
    ready.state, ready.window["amount"] = "overview", ("1/3", 656, 1828)
    assert run(ready, tmp_path)[-1] == "Bestätigen würde er: nein, erst 1 von 3 Kopien da"
    assert ready.ascended == 0
