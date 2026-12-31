"""Probelauf für die Shops im Emporium: liest Waren und Preise und meldet, was er kaufen würde.

Der Bot kauft hier nichts. Er öffnet das Fenster einer Ware, liest es und geht zurück. "Purchase"
sucht er nur, um das Fenster zu erkennen, angetippt wird es nie.
Positionen und Texte stammen aus dem echten Spiel vom 23.12.2026 (Recruitment, Arena, Friendship).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from difflib import SequenceMatcher

import cv2
import numpy as np

from .. import guide
from ..bot import Bot
from ..errors import BotError
from ..vision import LOWER, Line, Screen
from . import diamonds

log = logging.getLogger("afkbot")

GUIDE = "prydwen.gg, Stand Mai 2025"
TABS = (0.0, 0.12, 0.2, 0.9)  # Reiter der Shops links
SHELF = (230, 600, 1080, 1650)  # hier liegen die Waren
NUMBER = re.compile(r"[^\w%+\-]?\s*(\d[\d,.]*)")
REST = re.compile(r"(\d+)\s*/\s*(\d+)")
SAME_ICON = 0.75
MAX_WARES = 18
HERO_TIERS = "SA"  # Kopien nur von Helden, die in unserer Rangliste so weit oben stehen


@dataclass(frozen=True)
class Shop:
    name: str
    wanted: tuple[str, ...] = ()  # Namen in der Reihenfolge des Guides
    heroes: bool = False  # danach Heldenkopien nach unserer Rangliste
    about: str = ""  # oder ein Wort aus der Beschreibung
    save: bool = True  # auf die wichtigste Ware sparen, statt Unwichtigeres zu kaufen


SHOPS = (
    Shop("Recruitment Store", ("Epic Invite Letter", "Stellar Crystal")),
    Shop("Guild Store", ("Epic Invite Letter", "Stellar Crystal")),
    Shop("Arena Store", ("Stellar Crystal",), heroes=True),
    Shop("Dream Store", heroes=True),
    Shop("Friendship Store", about="affinity", save=False),
)


@dataclass(frozen=True)
class Ware:
    name: str
    about: str
    price: int
    left: int
    same_currency: bool
    diamonds: bool = False  # kostet Diamanten, auch wenn der Shop eine eigene Währung hat


@dataclass(frozen=True)
class Spot:
    """Eine Ware in der Übersicht. Ihr Name steht dort nicht."""

    x: int
    y: int
    left: int


def preview(bot: Bot) -> None:
    bot.open_menu("Emporium")
    try:
        if not bot.wait_until(lambda s: any(_tab(s, shop) for shop in SHOPS), timeout=8):
            bot.save_debug("shop")
            raise BotError("Im Emporium ist kein bekannter Shop zu sehen.")
        tiers = _tiers(bot)
        bot.note(f"Probelauf nach {GUIDE}, gekauft wird nichts")
        offers: list[diamonds.Offer] = []
        for shop in SHOPS:
            if tab := _tab(bot.look(), shop):
                bot.tap(tab, wait=2.5)
                offers += diamond_offers(shop, _visit(bot, shop, tiers))
        _diamond_plan(bot, offers)
    finally:
        bot.goto_overview()


def _tiers(bot: Bot) -> dict[str, str]:
    settings = bot.config["guide"]
    try:
        state = guide.load(
            bot.data_dir, settings["helden"], phase=settings["phase"], wishes=settings["ziele"]
        )
    except (guide.GuideError, ValueError) as error:
        log.warning("Ohne Rangliste keine Vorschläge für Heldenkopien: %s", error)
        return {}
    return state.guide["helden"]


def _tab(screen: Screen, shop: Shop) -> Line | None:
    # Der Name kann auf zwei Zeilen stehen, deshalb reicht das erste Wort.
    return screen.find(shop.name.split()[0], region=TABS, contains=True)


def diamond_offers(shop: Shop, wares: list[Ware]) -> list[diamonds.Offer]:
    """Was davon auf der Liste für Diamanten steht."""
    return [
        diamonds.Offer(wish, ware.price, ware.left)
        for ware in wares
        for wish in diamonds.WISHES
        if ware.diamonds and wish.shop == shop.name and _same_name(ware.name, wish.name)
    ]


def _diamond_plan(bot: Bot, offers: list[diamonds.Offer]) -> None:
    if not offers:
        bot.note("Diamanten: nichts von der Liste gesehen")
        return
    # Der Vorrat steht im Recruitment Store oben links neben der Shop-Währung.
    if tab := _tab(bot.look(), SHOPS[0]):
        bot.tap(tab, wait=2.5)
    stock = diamond_stock(bot.look())
    if stock is None:
        bot.save_debug("shop")
        bot.note("Diamanten: Vorrat nicht lesbar")
        return
    settings = bot.config["diamanten"]
    for line in diamonds.plan(offers, stock, settings["reserve"], settings["pro_tag"]):
        bot.note(line)


def _visit(bot: Bot, shop: Shop, tiers: dict[str, str]) -> list[Ware]:
    screen = bot.look()
    stock = _stock(screen)
    if stock is None:
        bot.save_debug("shop", screen)
        bot.note(f"{shop.name}: Vorrat nicht lesbar")
        return []
    wares = []
    for spot in spots(screen)[:MAX_WARES]:
        if spot.left and (ware := _read_ware(bot, shop, spot, stock)):
            log.info("%s: %s für %d, noch %d", shop.name, ware.name, ware.price, ware.left)
            wares.append(ware)
    if not wares:
        bot.save_debug("shop", screen)
        bot.note(f"{shop.name}: keine Ware gelesen")
        return []
    if unsure := [w.name for w in wares if not w.same_currency and not w.diamonds]:
        bot.note(f"{shop.name}: Währung nicht sicher erkannt, bleibt liegen: {', '.join(unsure)}")
    wishes = choose(shop, [w for w in wares if w.same_currency], tiers)
    bot.note(f"{shop.name}: " + plan(shop, wishes, stock))
    return wares


def spots(screen: Screen) -> list[Spot]:
    """Die Waren der Übersicht, erkannt an ihrem Preis und dem Rest wie "2/2" darunter."""
    x1, y1, x2, y2 = SHELF
    lines = [ln for ln in screen.lines if x1 < ln.x < x2 and y1 < ln.y < y2]
    rests = [(ln, int(m[1])) for ln in lines if (m := REST.fullmatch(ln.text.strip()))]
    found = []
    for line in lines:
        if NUMBER.fullmatch(line.text.strip()) is None:
            continue
        left = next((n for r, n in rests if 15 < r.y - line.y < 60 and abs(r.x - line.x) < 70), None)
        if left is None and rests:
            continue  # In diesem Shop hat jede Ware einen Rest, das hier ist kein Preis.
        found.append(Spot(line.x, line.y - 110, 1 if left is None else left))
    return sorted(found, key=lambda s: (s.y // 60, s.x))


def _read_ware(bot: Bot, shop: Shop, spot: Spot, stock: int) -> Ware | None:
    window = open_window(bot, shop, spot)
    ware = read_window(window, spot.left, stock) if window else None
    if window and ware and ware.diamonds:
        bot.save_once("kauffenster_diamanten", window)
    elif window and (ware is None or not ware.same_currency):
        bot.save_debug("kauffenster", window)
    close_window(bot, shop, window)
    return ware


def open_window(bot: Bot, shop: Shop, spot: Spot) -> Screen | None:
    if not bot.tap_point((spot.x, spot.y), shop.name.split()[0], wait=1.5):
        return None
    # Den Knopf braucht der Bot hier nur, um das Kauffenster zu erkennen.
    return bot.wait_until(lambda s: s if s.find("Purchase", region=LOWER) else None, timeout=4)


def close_window(bot: Bot, shop: Shop, window: Screen | None) -> None:
    if window or _tab(bot.look(), shop) is None:
        bot.back(wait=1.5)
    if not bot.wait_until(lambda s: _tab(s, shop) and not s.find("Purchase", region=LOWER), timeout=5):
        raise BotError("Das Kauffenster ging nicht zu.")


def read_window(screen: Screen, left: int, stock: int) -> Ware | None:
    names = [ln for ln in screen.lines if 915 < ln.y < 1005 and ln.left < 500 and _letters(ln.text)]
    prices = [ln for ln in screen.lines if 1805 < ln.y < 1880 and _value(ln) is not None]
    if not names or len(prices) != 1:
        return None
    name = min(names, key=lambda ln: abs(ln.y - 960) + abs(ln.x - 340)).text.strip()
    about = " ".join(ln.text for ln in screen.lines if 1080 < ln.y < 1500)
    costs_diamonds = diamonds.is_diamond(_price_icon(screen, prices[0]))
    # Diamanten zählen nie als Shop-Währung, auch wenn sie im Kauffenster rechts oben stehen.
    same = not costs_diamonds and _stock(screen) == stock and same_currency(screen, prices[0])
    return Ware(name, about, _value(prices[0]) or 0, left, same, costs_diamonds)


def _letters(text: str) -> str:
    return re.sub(r"[^a-z]", "", text.lower())


def _value(line: Line) -> int | None:
    found = NUMBER.fullmatch(line.text.strip())
    return int(re.sub(r"\D", "", found[1])) if found else None


def _stock_line(screen: Screen) -> Line | None:
    """Die Shop-Währung steht ganz rechts oben. Links davon stehen Diamanten oder Gold."""
    return next((ln for ln in screen.lines if ln.y < 75 and ln.x > 850 and _value(ln) is not None), None)


def _stock(screen: Screen) -> int | None:
    line = _stock_line(screen)
    return _value(line) if line else None


def diamond_stock(screen: Screen) -> int | None:
    """Der Vorrat an Diamanten, erkannt am Symbol links neben der Zahl. None, wenn er nicht eindeutig ist."""
    found = [
        _value(ln)
        for ln in screen.lines
        if ln.y < 75
        and _value(ln) is not None
        # Die Zahl steht mittig im Feld, bei wenigen Stellen ist das Symbol weiter weg.
        and diamonds.is_diamond(screen.image[0:75, max(0, ln.left - 110) : ln.left])
    ]
    return found[0] if len(found) == 1 else None


def _price_icon(screen: Screen, price: Line) -> np.ndarray:
    return screen.image[price.y - 38 : price.y + 38, max(0, price.left - 85) : price.left + 5]


def same_currency(screen: Screen, price: Line) -> bool:
    """Vergleicht das Symbol neben dem Preis mit dem neben dem Vorrat oben rechts."""
    stock = _stock_line(screen)
    if stock is None:
        return False
    icon = screen.image[max(0, stock.y - 17) : stock.y + 17, max(0, stock.left - 50) : max(0, stock.left - 8)]
    area = _price_icon(screen, price)
    if min(icon.shape[:2]) < 20 or icon.std() < 10:
        return False
    best = 0.0
    for scale in np.arange(0.7, 1.35, 0.05):
        part = cv2.resize(icon, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        if part.shape[0] <= area.shape[0] and part.shape[1] <= area.shape[1]:
            best = max(best, float(cv2.matchTemplate(area, part, cv2.TM_CCOEFF_NORMED).max()))
    log.info("Übereinstimmung der Währung: %.2f", best)
    return best >= SAME_ICON


def _same_name(read: str, wanted: str) -> bool:
    # Leerzeichen gehen beim Lesen verloren. "Invite Letter" ist nicht "Epic Invite Letter".
    return SequenceMatcher(None, _letters(read), _letters(wanted)).ratio() >= 0.92


def choose(shop: Shop, wares: list[Ware], tiers: dict[str, str]) -> list[Ware]:
    """Nur Waren von der Liste, wichtigste zuerst. Reduzierte kommen vor denselben zum vollen Preis."""

    def rank(ware: Ware) -> int | None:
        for place, wanted in enumerate(shop.wanted):
            if _same_name(ware.name, wanted):
                return place
        if shop.heroes:
            tier = next((t for hero, t in tiers.items() if _same_name(ware.name, hero)), "")
            if tier and tier in HERO_TIERS:
                return len(shop.wanted) + HERO_TIERS.index(tier)
        return 50 if shop.about and shop.about in ware.about.lower() else None

    def key(ware: Ware) -> tuple[bool, int, int]:
        cheaper = any(_same_name(o.name, ware.name) and o.price < ware.price for o in wares)
        return cheaper, rank(ware) or 0, ware.price

    return sorted((w for w in wares if rank(w) is not None), key=key)


def plan(shop: Shop, wishes: list[Ware], stock: int) -> str:
    """Was der Bot mit diesem Vorrat kaufen würde."""
    if not wishes:
        return f"nichts von der Liste dabei, Vorrat {stock}"
    parts, rest, missing = [], stock, ""
    for ware in wishes:
        amount = min(ware.left, rest // ware.price) if ware.price else 0
        if amount:
            parts.append(f"{amount}x {ware.name} für {amount * ware.price}")
            rest -= amount * ware.price
        if amount < ware.left and shop.save:
            missing = f", dann sparen auf {ware.name} ({rest} von {ware.price})"
            break
    bought = "würde kaufen: " + ", ".join(parts) if parts else "würde jetzt nichts kaufen"
    return f"{bought}{missing}, Vorrat {stock} -> {rest}"
