import json

import cv2
import pytest
from test_summon import letter, put

from afkbot import config as config_module
from afkbot.bot import PopupResult
from afkbot.errors import BotError, NotAvailable
from afkbot.tasks import TASKS, diamonds, spend

QUESTION = "Use x50 to get 120 minutes worth of AFK Rewards? Remaining daily chances: 1"
FREE = "Use a free Instant AFK attempt to get 120 minutes worth of AFK Rewards. Remaining attempts: 1"


def gem(size):
    return cv2.resize(diamonds.ICON, size, interpolation=cv2.INTER_CUBIC)


@pytest.fixture
def guild(game):  # noqa: C901
    """Emporium mit Gilden-Shop und Sanduhr. Diamanten gehen beim Kaufen wirklich ab."""
    game.gems, game.price, game.takes, game.left = 6370, 210, None, 1
    game.name, game.icon, game.extra, game.after = "Invite Letter", gem, [], None
    game.bought, game.free = [], 0
    game.add("menu", [("Emporium", 540, 1200), ("Trolley", 300, 1200), ("Inventory", 700, 1200)],
             {(540, 1200): "recruitment"})  # fmt: skip
    tabs = [("Recruitment Store", 98, 351), ("Guild Store", 98, 539)]
    links = {(98, 351): "recruitment", (98, 539): "shop"}
    game.add("recruitment", [], links)
    game.screens["recruitment"]["texts"] = lambda: [*tabs, (str(game.gems), 647, 37), ("220", 928, 37)]

    def shelf():
        return [*tabs, ("25500", 928, 37), (str(game.price), 342, 878), (f"{game.left}/1", 342, 913)]

    def purchase():
        game.bought.append(game.name)
        game.gems -= game.price if game.takes is None else game.takes
        game.left, game.state = 0, "reward"
        if game.after:
            game.ask(game.after)

    game.add("shop", [], links | {(342, 768): "ware"})
    game.screens["shop"]["texts"] = shelf
    game.add("ware", [], {(632, 1784): purchase})
    game.screens["ware"]["texts"] = lambda: [
        (game.name, 340, 960), ("Purchase", 632, 1784), (str(game.price), 629, 1840), (str(game.gems), 942, 34),
        *game.extra,
    ]  # fmt: skip
    game.add("reward", [("Tap to close", 540, 1800)], {(540, 1800): "shop"})

    def paid():
        game.gems -= 50
        game.bought.append("Sanduhr")
        game.state = "afk_reward"

    def tap():
        if game.free:
            game.ask(FREE, lambda: setattr(game, "free", game.free - 1))
        else:
            game.ask(game.question, paid, icon=True)

    game.question = QUESTION
    game.add("progress", [("AFK Rewards", 540, 300)], {(956, 1478): tap})
    game.add("afk_reward", [("Tap to close", 540, 1800)], {(540, 1800): "progress"})
    plain, back = game.screenshot, game.back

    def screenshot():
        image = plain()
        if game.popup:
            if game.popup["icon"]:
                put(image, game.icon((44, 40)), 230, 930)
            return image
        for line in game.read(image):
            if line.text.isdigit() and line.x == 647:
                put(image, gem((40, 36)), line.left - 60, 15)
            if game.state == "ware" and line.x == 629:
                put(image, game.icon((36, 32)), line.left - 50, line.y - 16)
        return image

    game.screenshot = screenshot
    game.back = lambda: (
        setattr(game, "state", "shop") if game.state in ("ware", "reward") and not game.popup else back()
    )
    return game


def run(game, tmp_path, **settings):
    bot = game.bot(tmp_path, diamanten={"ausgeben": True, **settings})
    TASKS["diamanten"][1](bot)
    return "\n".join(bot.notes)


def test_buys_letter_and_hourglass_once_a_day(guild, tmp_path, monkeypatch):
    text = run(guild, tmp_path)
    assert guild.bought == ["Invite Letter", "Sanduhr"]
    assert "Invite Letter für 210 gekauft, 6370 -> 6160" in text
    assert "Sanduhr für 50 gekauft, 6160 -> 6110" in text
    guild.left = 1
    assert "für heute alles erledigt" in run(guild, tmp_path)
    assert len(guild.bought) == 2
    day = spend.game_day()
    monkeypatch.setattr(spend, "game_day", lambda: day.replace(year=day.year + 1))
    run(guild, tmp_path)
    assert len(guild.bought) == 4


def test_off_by_default(guild, tmp_path):
    bot = guild.bot(tmp_path)
    TASKS["diamanten"][1](bot)
    assert guild.bought == [] and guild.taps == []


@pytest.mark.parametrize(
    "change",
    [
        {"price": 300},
        {"name": "Epic Invite Letter"},
        {"name": "Acorn"},
        {"icon": letter},
        {"extra": [("4,99 €", 300, 1500)]},
        {"left": 0},
    ],
)
def test_buys_nothing_else_in_the_shop(guild, tmp_path, change):
    for name, value in change.items():
        setattr(guild, name, value)
    run(guild, tmp_path, sanduhr=False)
    assert guild.bought == [] and guild.gems == 6370


@pytest.mark.parametrize(
    ("settings", "bought"),
    [
        ({"reserve": 6370}, []),
        ({"reserve": 6161}, ["Sanduhr"]),
        ({"reserve": 6160}, ["Invite Letter"]),
        ({"pro_tag": 210}, ["Invite Letter"]),
        ({"pro_tag": 209}, ["Sanduhr"]),
        ({"pro_tag": 0}, []),
        ({"sanduhr": False}, ["Invite Letter"]),
    ],
)
def test_reserve_and_daily_limit(guild, tmp_path, settings, bought):
    run(guild, tmp_path, **settings)
    assert guild.bought == bought


def test_stops_for_good_when_more_is_gone(guild, tmp_path):
    guild.takes = 300
    with pytest.raises(BotError, match="Gebe keine Diamanten mehr aus"):
        run(guild, tmp_path)
    guild.left = 1
    with pytest.raises(NotAvailable, match="diamanten.json löschen"):
        run(guild, tmp_path)
    assert guild.bought == ["Invite Letter"]


def test_unchanged_stock_is_no_purchase_and_no_second_try(guild, tmp_path):
    guild.takes = 0
    assert "Invite Letter nicht gekauft" in run(guild, tmp_path, sanduhr=False)
    guild.left = 1
    run(guild, tmp_path, sanduhr=False)
    assert len(guild.bought) == 1


def test_unknown_question_after_the_tap_is_declined(guild, tmp_path):
    guild.after = "Spend 210 Diamonds?"
    run(guild, tmp_path, sanduhr=False)
    assert guild.confirmed == []


def test_unreadable_stock_or_file_buys_nothing(guild, tmp_path, monkeypatch):
    (tmp_path / "diamanten.json").write_text("{}", encoding="utf-8")
    with pytest.raises(BotError, match="nicht lesbar"):
        run(guild, tmp_path)
    (tmp_path / "diamanten.json").unlink()
    monkeypatch.setattr(spend.shops, "diamond_stock", lambda _screen: None)
    with pytest.raises(BotError, match="nicht sicher lesbar"):
        run(guild, tmp_path)
    assert guild.bought == []


# ---- Sanduhr ----


def test_free_attempts_come_first(guild, tmp_path):
    guild.free = 2
    run(guild, tmp_path)
    assert guild.confirmed == [FREE, FREE, QUESTION]


def test_free_attempts_stay_for_the_evening(guild, tmp_path):
    (tmp_path / "sanduhr-abends.txt").touch()
    guild.free = 2
    run(guild, tmp_path)
    assert guild.confirmed == [] and guild.bought == ["Invite Letter"]


@pytest.mark.parametrize(
    "question",
    [
        QUESTION.replace("x50", "x100"),
        QUESTION.replace("x50", "x500"),
        QUESTION.replace("120 minutes", "1 minutes"),
        "Use x50 to buy a bundle?",
    ],
)
def test_only_the_known_question(guild, tmp_path, question):
    guild.question = question
    run(guild, tmp_path)
    assert guild.bought == ["Invite Letter"]


def test_lost_spaces_do_not_matter(guild, tmp_path):
    guild.question = "Use x50toget 120minutes worth ofAFK Rewards?Remaining daily chances:1"
    run(guild, tmp_path)
    assert guild.bought == ["Invite Letter", "Sanduhr"]


def test_question_needs_the_diamond_icon(guild, tmp_path):
    guild.icon = letter
    run(guild, tmp_path)
    assert guild.bought == []


def test_everywhere_else_the_paid_question_is_still_declined(guild, tmp_path):
    bot = guild.bot(tmp_path, diamanten={"ausgeben": True})
    guild.ask(QUESTION, icon=True)
    assert bot.handle_popup() is PopupResult.COSTS
    assert guild.confirmed == []


# ---- Einschalten ----


@pytest.mark.parametrize(
    "before",
    [None, "", "[guide]\nphase = 'mittel'\n", "[diamanten]\nreserve = 5000\nausgeben = false\n[guide]\nphase = 'mittel'\n",
     "[diamanten] # meins\nreserve = 5000"],
)  # fmt: skip
def test_switch_on_keeps_everything_else(tmp_path, before):
    own = tmp_path / "eigene-config.toml"
    if before is not None:
        own.write_text(before, encoding="utf-8")
    config_module.switch_on_diamonds(tmp_path)
    config_module.switch_on_diamonds(tmp_path)
    config = config_module.load(tmp_path / "config.toml")
    assert config["diamanten"]["ausgeben"] is True
    assert config["diamanten"]["reserve"] == (5000 if before and "5000" in before else 3000)
    assert config["guide"]["phase"] == ("mittel" if before and "mittel" in before else "auto")
    names = config["ablauf"]["aufgaben"]
    assert names.count("diamanten") == 1 and names.index("diamanten") < names.index("quests")


def test_not_in_the_run_while_off(tmp_path):
    assert "diamanten" not in config_module.load(tmp_path / "config.toml")["ablauf"]["aufgaben"]


def test_ledger_is_written_before_the_tap(guild, tmp_path):
    guild.takes = 0
    run(guild, tmp_path, sanduhr=False)
    assert json.loads((tmp_path / "diamanten.json").read_text(encoding="utf-8"))["ausgegeben"] == 210
