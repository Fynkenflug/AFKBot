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
    assert notes == ["Gunnar: Mythic+ -> Supreme, laut Guide 2 weitere Kopien", "Das Fenster passt dazu"]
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
