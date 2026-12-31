import cv2
import numpy as np
import pytest
from test_summon import diamond, letter, put

from afkbot.config import DEFAULTS
from afkbot.tasks import TASKS, diamonds, shops
from afkbot.tasks.shops import SHOPS, Shop, Ware
from afkbot.vision import Line, Screen

RECRUIT, ARENA, FRIEND = SHOPS[0], SHOPS[2], SHOPS[4]
TABS = [("Recruitment Store", 98, 365), ("Arena Store", 98, 558), ("Friendship Store", 98, 748)]
# Übersicht des Recruitment Store aus dem echten Spiel (23.12.2026)
WARES = {
    (342, 878): ("InviteLetter", 280, 10, "Used to recruit all heroes at the Noble Tavern."),
    (501, 878): ("Epic InviteLetter", 240, 2, ""),
    (660, 878): ("Epic Invite Letter", 480, 3, ""),
    (819, 878): ("Stellar Crystal", 310, 2, ""),
    (978, 878): ("Stellar Crystal", 620, 0, ""),
    (342, 1178): ("A-Level Soulstone", 68, 72, ""),
}


@pytest.fixture
def emporium(game, monkeypatch):
    """Ein Shop mit Vorrat und Kauffenstern. "Purchase" darf nie angetippt werden."""
    game.stock, game.icon = 800, letter
    monkeypatch.setattr(shops, "_tiers", lambda _bot: {})
    game.add("menu", [("Emporium", 540, 1200), ("Trolley", 300, 1200), ("Inventory", 700, 1200)],
             {(540, 1200): "shop"})  # fmt: skip

    def shelf():
        texts = [
            *TABS[:1],
            ("5140", 647, 37),
            (str(game.stock), 940, 37),
            ("-50 %", 501, 700),
            ("x10", 300, 1100),
        ]
        for (x, y), (_, price, left, _about) in WARES.items():
            texts += [(str(price), x, y), (f"{left}/{max(left, 3)}", x, y + 35)]
        return texts

    game.add("shop", [], {(x, y - 110): f"ware{x}-{y}" for x, y in WARES} | {(98, 365): "shop"})
    game.screens["shop"]["texts"] = shelf
    for (x, y), (name, price, _left, about) in WARES.items():
        game.add(f"ware{x}-{y}", [
            (name, 340, 960), ("x1", 1005, 1025), ("Epic", 196, 1043), ("Owned: 4", 349, 1042), (about, 439, 1202),
            ("Purchase", 632, 1784), (str(price), 629, 1840), ("", 942, 34),
        ], {(632, 1784): lambda: pytest.fail("Gekauft!"), (629, 1840): lambda: pytest.fail("Gekauft!")})  # fmt: skip
        texts = game.screens[f"ware{x}-{y}"]["texts"]
        game.screens[f"ware{x}-{y}"]["texts"] = lambda t=texts: [
            *(t() if callable(t) else t)[:-1], (str(game.stock), 942, 34)
        ]  # fmt: skip
    plain, back = game.screenshot, game.back

    def screenshot():
        image = plain()
        if game.state.startswith("ware") and not game.popup:
            for size, y, icon in (
                ((42, 34), 34, letter),
                ((36, 29), 1840, game.icon),
            ):
                line = next(ln for ln in game.read(image) if abs(ln.y - y) < 3 and ln.text.isdigit())
                put(image, icon(size), line.left - 50, y - size[1] // 2)
        return image

    game.screenshot = screenshot
    game.back = lambda: setattr(game, "state", "shop") if game.state.startswith("ware") else back()
    return game


def run(game, tmp_path):
    bot = game.bot(tmp_path)
    bot.open_menu = lambda _entry: setattr(game, "state", "shop")
    TASKS["shop_vorschau"][1](bot)
    return "\n".join(bot.notes)


def test_names_what_it_would_buy_and_buys_nothing(emporium, tmp_path):
    text = run(emporium, tmp_path)
    # Reduzierte zuerst: 2 x 240, dann 1 x 310, und auf den zweiten Kristall wird gespart.
    assert "würde kaufen: 2x Epic InviteLetter für 480, 1x Stellar Crystal für 310" in text
    assert "sparen auf Stellar Crystal (10 von 310), Vorrat 800 -> 10" in text
    assert "InviteLetter für 280" not in text
    assert all(state != "ware978-878" for state, *_ in emporium.taps)  # ausverkauft, nicht geöffnet
    assert emporium.state == "overview"


def test_other_currency_is_never_suggested(emporium, tmp_path):
    emporium.icon = diamond
    text = run(emporium, tmp_path)
    assert "Währung nicht sicher erkannt" in text
    assert "würde kaufen" not in text
    assert list((tmp_path / "debug").glob("*kauffenster.png"))


def test_unreadable_stock_is_reported(emporium, tmp_path, monkeypatch):
    monkeypatch.setattr(shops, "_stock", lambda _screen: None)
    assert "Vorrat nicht lesbar" in run(emporium, tmp_path)


def test_not_in_the_standard_run():
    assert "shop_vorschau" not in DEFAULTS["ablauf"]["aufgaben"]


# ---- Auswahl ----


def ware(name, price, left=1, about=""):
    return Ware(name, about, price, left, True)


def test_invite_letter_is_not_the_epic_one():
    assert shops.choose(RECRUIT, [ware("InviteLetter", 280), ware("Invite Letter", 100)], {}) == []


def test_saves_for_the_most_important_ware():
    wishes = shops.choose(RECRUIT, [ware("Stellar Crystal", 310), ware("EpicInviteLetter", 480)], {})
    assert shops.plan(RECRUIT, wishes, 400) == (
        "würde jetzt nichts kaufen, dann sparen auf EpicInviteLetter (400 von 480), Vorrat 400 -> 400"
    )


def test_hero_copies_follow_our_ranking():
    own = [ware("Igor", 9600), ware("Lucca", 9600), ware("Twilight Essence", 10), ware("Harak", 9600)]
    wishes = shops.choose(
        ARENA, [*own, ware("Stellar Crystal", 2400)], {"Igor": "C", "Lucca": "A", "Harak": "S"}
    )
    assert [w.name for w in wishes] == ["Stellar Crystal", "Harak", "Lucca"]


def test_friendship_store_takes_affinity_items_every_day():
    items = [ware("Rose", 120, about="Raises hero Affinity by 10."), ware("Wave", 500, about="A gesture."),
             ware("Cake", 150, about="Raises hero Affinity by 20.")]  # fmt: skip
    wishes = shops.choose(FRIEND, items, {})
    assert shops.plan(FRIEND, wishes, 200) == "würde kaufen: 1x Rose für 120, Vorrat 200 -> 80"


def test_empty_list():
    assert "nichts von der Liste" in shops.plan(Shop("X"), [], 5)


def test_stock_icon_on_plain_ground_is_no_match():
    image = np.full((1920, 1080, 3), 90, np.uint8)
    cv2.putText(image, "310", (900, 45), cv2.FONT_HERSHEY_SIMPLEX, 1, (255, 255, 255))
    screen = shops.Screen(image, [shops.Line("310", 942, 34, 910)])
    assert not shops.same_currency(screen, shops.Line("280", 629, 1840, 600))


# ---- Diamanten ----

DAILY, EPIC = diamonds.WISHES[:2]


def gem(size):
    return cv2.resize(diamonds.ICON, size, interpolation=cv2.INTER_CUBIC)


def bar(*stocks):
    """Leiste oben mit Vorräten: Symbol, Zahl, linker Rand der Zahl."""
    image, lines = np.full((1920, 1080, 3), (70, 80, 90), np.uint8), []
    for icon, value, left in stocks:
        put(image, icon((40, 36)), left - 80, 15)
        lines.append(Line(value, left + 40, 34, left))
    return Screen(image, lines)


def test_diamond_stock_is_found_by_its_icon():
    assert shops.diamond_stock(bar((gem, "6,370", 600), (letter, "60", 880))) == 6370
    assert shops.diamond_stock(bar((letter, "60", 880))) is None
    assert shops.diamond_stock(bar((gem, "6370", 600), (gem, "20", 880))) is None  # nicht eindeutig


@pytest.mark.parametrize("ground", [(225, 245, 250), (60, 180, 90), (40, 40, 50)])
def test_diamond_is_known_on_every_ground(ground):
    area = np.full((76, 90, 3), ground, np.uint8)
    assert not diamonds.is_diamond(area)
    put(area, letter((40, 30)), 10, 10)
    assert not diamonds.is_diamond(area)
    put(area, gem((36, 32)), 10, 10)
    assert diamonds.is_diamond(area)


def test_diamond_price_is_never_the_shop_currency(emporium, tmp_path, monkeypatch):
    """Auch dann nicht, wenn oben rechts selbst Diamanten stehen."""
    monkeypatch.setattr(shops, "same_currency", lambda *_: True)
    emporium.icon = gem
    text = run(emporium, tmp_path)
    assert "würde kaufen" not in text and "Währung nicht sicher" not in text
    assert "Diamanten: nichts von der Liste gesehen" in text  # die Liste gilt nur für den Gilden-Shop
    assert len(list((tmp_path / "debug").glob("*kauffenster_diamanten.png"))) == 1


def test_suggests_the_daily_letter_and_buys_nothing(emporium, tmp_path, monkeypatch):
    emporium.icon = gem
    wish = diamonds.Wish("Recruitment Store", "Invite Letter", 280)
    monkeypatch.setattr(diamonds, "WISHES", (wish,))
    monkeypatch.setattr(shops, "diamond_stock", lambda _screen: 6370)
    assert "würde kaufen: 1x Invite Letter für 280, 6370 -> 6090" in run(emporium, tmp_path)


def test_unreadable_diamonds_give_no_suggestion(emporium, tmp_path, monkeypatch):
    emporium.icon = gem
    monkeypatch.setattr(diamonds, "WISHES", (diamonds.Wish("Recruitment Store", "Invite Letter", 280),))
    text = run(emporium, tmp_path)
    assert "Diamanten: Vorrat nicht lesbar" in text and "würde kaufen" not in text


def test_only_wares_from_the_list_in_their_shop():
    wares = [
        Ware("InviteLetter", "", 210, 1, False, True),
        Ware("Epic Invite Letter", "", 480, 1, True, False),  # Shop-Währung
        Ware("Acorn", "", 10, 1, False, True),
    ]
    assert shops.diamond_offers(SHOPS[1], wares) == [diamonds.Offer(DAILY, 210, 1)]
    assert shops.diamond_offers(RECRUIT, wares) == []


@pytest.mark.parametrize(
    ("stock", "per_day", "bought"),
    [(6370, 500, "1x Invite Letter für 210, 6370 -> 6160"), (3209, 500, "nichts"), (6370, 200, "nichts"),
     (3210, 210, "3210 -> 3000"), (100, 500, "100 -> 100")],
)  # fmt: skip
def test_reserve_and_daily_limit(stock, per_day, bought):
    assert bought in diamonds.plan([diamonds.Offer(DAILY, 210, 1)], stock, 3000, per_day)[1]


def test_full_price_and_unknown_price_are_only_reported():
    lines = diamonds.plan([diamonds.Offer(EPIC, 480, 2), diamonds.Offer(DAILY, 300, 1)], 9000, 3000, 500)
    assert "würde jetzt nichts kaufen, 9000 -> 9000" in lines[1]
    assert "Preis erst noch prüfen: Epic Invite Letter für 480" in lines[2]
    assert "zu teuer: Invite Letter für 300 (noch 1), höchstens 210" in lines[3]
