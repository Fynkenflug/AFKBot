"""Gibt Diamanten nach Plan aus, außer bei "ausgeben = false" unter [diamanten].

Erlaubt sind genau zwei Dinge: Waren aus diamonds.WISHES mit bekanntem Höchstpreis und eine zusätzliche Sanduhr
für 50. Jede Ausgabe steht in diamanten.json, bevor der Bot tippt. Bricht der Lauf ab, gibt er also eher zu wenig
aus als zu viel. Danach vergleicht er den Vorrat. Fehlt etwas anderes als der Preis, hört er ganz auf, bis ein
Mensch die Datei löscht.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import UTC, date, datetime
from pathlib import Path

from ..bot import Bot, PopupResult
from ..errors import BotError, NotAvailable
from ..vision import LOWER, Popup, Screen
from . import diamonds, hourglass, shops

log = logging.getLogger("afkbot")

FILE = "diamanten.json"
HOURGLASS, HOURGLASS_PRICE = "Sanduhr", 50
HOURGLASS_BUTTON = (956, 1478)  # unter der Sanduhr stand am 22.12.2026 hier "x2"
# Echtes Spiel, 23.12.2026: "Use x50 to get 120 minutes worth of AFK Rewards? Remaining daily chances: 1"
# Am 31.12.2026 las die Texterkennung "Use" als eigenes Wort erst nach der Zeile.
PAID_QUESTION = re.compile(
    r"(?:use\s*[x×]\s?50\s*to\s*get\s*120\s*minutes\s*worth\s*of"
    r"|[x×]\s?50\s*to\s*get\s*120\s*minutes\s*worth\s*of\s*use)\s*afk\s*rewards\s*\?"
    r"\s*remaining\s*daily\s*chances\s*:\s*\d",
    re.I,
)
REAL_MONEY = re.compile(r"[€$£¥₩]|\b(?:USD|EUR|CHF)\b", re.I)
TOO_FEW = "reichen gerade nicht"
MAX_LOOKS = 8  # so viele Waren öffnet er höchstens, die täglichen stehen oben


def game_day() -> date:
    return datetime.now(UTC).date()


class Ledger:
    """Was heute schon ausgegeben und erledigt ist. Der Tag wechselt mit dem Spiel um 0 Uhr UTC."""

    def __init__(self, folder: Path) -> None:
        self.path = folder / FILE
        self.short = False  # gerade zu wenig Diamanten, später am Tag noch einmal versuchen
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.locked = str(data["gesperrt"])
            same_day = data["tag"] == game_day().isoformat()
            self.spent = int(data["ausgegeben"]) if same_day else 0
            self.done = [str(name) for name in data["erledigt"]] if same_day else []
        except FileNotFoundError:
            self.locked, self.spent, self.done = "", 0, []
        except (ValueError, KeyError, TypeError) as error:
            raise BotError(f"{FILE} ist nicht lesbar, gebe nichts aus. Bitte die Datei löschen.") from error

    def _save(self) -> None:
        data = {
            "tag": game_day().isoformat(),
            "ausgegeben": self.spent,
            "erledigt": self.done,
            "gesperrt": self.locked,
        }
        self.path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")

    def finish(self, name: str, price: int = 0) -> None:
        self.spent += price
        self.done.append(name)
        self._save()

    def lock(self, why: str) -> None:
        self.locked = why
        self._save()


def run(bot: Bot) -> None:
    settings = bot.config["diamanten"]
    if not settings["ausgeben"]:
        bot.note("Diamanten ausgeben ist aus, einschalten mit diamanten-an.bat")
        return
    ledger = Ledger(bot.data_dir)
    if ledger.locked:
        raise NotAvailable(f"Gebe keine Diamanten mehr aus: {ledger.locked}. Zum Fortsetzen {FILE} löschen")
    todo = [w.name for w in diamonds.WISHES if w.limit is not None and w.name not in ledger.done]
    paid_hourglass = settings["sanduhr"] and HOURGLASS not in ledger.done
    if not todo and not paid_hourglass:
        bot.note("Diamanten: für heute alles erledigt")
        return
    try:
        stock = _stock(bot)
        if todo:
            stock = _shop(bot, ledger, stock)
        if paid_hourglass and _affordable(bot, ledger, stock, HOURGLASS_PRICE):
            _hourglass(bot, ledger, stock)
    finally:
        bot.goto_overview()


def _affordable(bot: Bot, ledger: Ledger, stock: int, price: int) -> bool:
    settings = bot.config["diamanten"]
    if stock - price < settings["reserve"]:
        ledger.short = True
        reserve = f", die Reserve ist {settings['reserve']}" if settings["reserve"] else ""
        bot.note(f"Diamanten: {stock} {TOO_FEW} für {price}{reserve}")
        return False
    if ledger.spent + price > settings["pro_tag"]:
        bot.note(f"Diamanten: Tageslimit von {settings['pro_tag']} erreicht")
        return False
    return True


# ---- Vorrat ----


def _stock(bot: Bot) -> int:
    """Der Vorrat, gelesen im Emporium. Bei zwei verschiedenen Werten gilt keiner."""
    bot.goto_overview()
    bot.open_menu("Emporium")
    if not bot.wait_until(lambda s: shops._tab(s, shops.SHOPS[0]), timeout=8):
        bot.save_debug("diamanten")
        raise BotError("Im Emporium fehlt der Recruitment Store, gebe keine Diamanten aus.")
    bot.tap(shops._tab(bot.look(), shops.SHOPS[0]), wait=2.5)
    first = shops.diamond_stock(bot.look())
    bot.sleep(1)
    second = shops.diamond_stock(bot.look())
    if first is None or first != second:
        bot.save_debug("diamanten")
        raise BotError("Vorrat an Diamanten nicht sicher lesbar, gebe nichts aus.")
    return first


def _check(bot: Bot, ledger: Ledger, name: str, before: int, price: int) -> int:
    """Vergleicht den Vorrat nach einer Ausgabe. Bei einer Abweichung ist Schluss."""
    try:
        after = _stock(bot)
    except BotError:
        ledger.lock(f"Vorrat nach {name} nicht lesbar")
        raise
    if after == before - price:
        bot.note(f"Diamanten: {name} für {price} gekauft, {before} -> {after}")
    elif after == before:
        bot.note(f"Diamanten: {name} nicht gekauft, Vorrat unverändert. Bilder siehe Ordner debug")
    else:
        bot.save_debug("diamanten")
        ledger.lock(f"nach {name} für {price} ging der Vorrat von {before} auf {after}")
        raise BotError(f"Gebe keine Diamanten mehr aus: {ledger.locked}.")
    return after


# ---- Gilden-Shop ----


def _shop(bot: Bot, ledger: Ledger, stock: int) -> int:
    for shop in shops.SHOPS:
        open_wishes = [
            w.name
            for w in diamonds.WISHES
            if w.shop == shop.name and w.limit is not None and w.name not in ledger.done
        ]
        if not open_wishes:
            continue
        tab = shops._tab(bot.look(), shop)
        if tab is None:
            bot.note(f"Diamanten: {shop.name} ist noch nicht offen")
            continue
        bot.tap(tab, wait=2.5)
        stock = _visit(bot, ledger, shop, stock)
        for name in open_wishes:  # heute nicht noch einmal alles öffnen
            if name not in ledger.done and not ledger.short:
                ledger.finish(name)
    return stock


def _visit(bot: Bot, ledger: Ledger, shop: shops.Shop, stock: int) -> int:
    for spot in [s for s in shops.spots(bot.look()) if s.left][:MAX_LOOKS]:
        window = shops.open_window(bot, shop, spot)
        ware = shops.read_window(window, spot.left, -1) if window else None
        offers = shops.diamond_offers(shop, [ware]) if ware else []
        wish = offers[0].wish if offers else None
        if wish and wish.name in ledger.done:
            wish = None
        if (
            wish
            and _worth_it(bot, ledger, offers[0], stock)
            and _purchase(bot, ledger, wish.name, spot, ware)
        ):
            return _check(bot, ledger, wish.name, stock, ware.price)
        shops.close_window(bot, shop, window)
        if wish and wish.limit is not None:
            return stock  # gefunden, aber zu teuer oder die Grenzen sind erreicht
    bot.note(f"Diamanten: im {shop.name} heute nichts mehr von der Liste")
    return stock


def _worth_it(bot: Bot, ledger: Ledger, offer: diamonds.Offer, stock: int) -> bool:
    if offer.wish.limit is None:
        return False
    if not 0 < offer.price <= offer.wish.limit:
        bot.note(f"Diamanten: {offer.wish.name} kostet {offer.price}, höchstens {offer.wish.limit}")
        return False
    return _affordable(bot, ledger, stock, offer.price)


def _purchase(bot: Bot, ledger: Ledger, name: str, spot: shops.Spot, ware: shops.Ware) -> bool:
    """Tippt genau einmal auf "Purchase". Vorher muss ein zweiter Blick dasselbe zeigen."""
    bot.sleep(1)
    screen = bot.look()
    buttons = screen.find_all("Purchase", region=LOWER)
    safe = (
        shops.read_window(screen, spot.left, -1) == ware
        and len(buttons) == 1
        and not any(REAL_MONEY.search(ln.text) for ln in (*screen.lines, *screen.faint))
    )
    if not safe:
        bot.save_debug("diamanten", screen)
        bot.note("Diamanten: Kauffenster nicht sicher gelesen, kaufe nichts")
        return False
    bot.save_once("diamanten_vorher", screen)
    ledger.finish(name, ware.price)
    bot.tap(buttons[0], wait=2.5)
    bot.save_once("diamanten_nachher")
    for _ in range(4):  # Belohnung schließen. Eine unbekannte Rückfrage lehnt der Bot ab.
        if bot.handle_popup() is PopupResult.NONE and not bot.close_reward(timeout=1):
            break
    return True


# ---- Sanduhr ----


def _hourglass(bot: Bot, ledger: Ledger, stock: int) -> None:
    bot.goto_overview()
    hourglass.open_afk_screen(bot)
    if not bot.wait_for(*hourglass.AFK_SCREEN, contains=True, timeout=8):
        raise BotError("Der Bildschirm mit den AFK-Belohnungen sieht anders aus als erwartet.")
    for _ in range(4):  # Kostenlose Versuche kommen immer zuerst.
        if not bot.tap_point(HOURGLASS_BUTTON, *hourglass.AFK_SCREEN, wait=2):
            return
        screen = bot.look()
        popup = screen.popup()
        if popup and is_paid_question(screen, popup):
            ledger.finish(HOURGLASS, HOURGLASS_PRICE)
            bot.tap(popup.confirm, wait=2)
            bot.save_once("diamanten_sanduhr_nachher")
            bot.close_reward()
            _check(bot, ledger, HOURGLASS, stock, HOURGLASS_PRICE)
            return
        if (
            popup
            and re.search(r"free\s*instant\s*afk", popup.text, re.I)
            and hourglass.reserved_for_evening(bot.data_dir)
        ):
            bot._decline(popup)
            bot.note("Diamanten: keine Sanduhr gekauft, die kostenlosen sind für den Abend reserviert")
            return
        if popup is None or bot.handle_popup(screen) is not PopupResult.CONFIRMED:
            bot.save_debug("diamanten_sanduhr", screen)
            bot.note("Diamanten: keine Sanduhr für 50 gefunden, Bild siehe Ordner debug")
            return
        bot.close_reward()


def is_paid_question(screen: Screen, popup: Popup) -> bool:
    """Genau die Frage aus dem Spiel, mit dem Zeichen der Diamanten vor "x50"."""
    line = next((ln for ln in screen.lines if re.search(r"[x×]\s?50(?!\d)", ln.text, re.I)), None)
    if line is None or popup.faint or not PAID_QUESTION.search(popup.text):
        return False
    area = screen.image[max(0, line.y - 40) : line.y + 40, 150:930]
    return diamonds.is_diamond(area) or diamonds.is_diamond(area, diamonds.QUESTION_ICON)
