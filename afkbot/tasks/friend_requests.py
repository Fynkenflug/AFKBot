"""Freundesanfragen: an stärkere Spieler schicken und von stärkeren Spielern annehmen (Plan 23).

Das Spiel schlägt unter "Add Friends" immer einen Spieler mit seiner Kampfkraft vor (Bild vom 29.12.2026).
"Friend" schickt die Anfrage, "Suggested 3/3" zeigt jemand anderen. Das Schicken ist in den
Vorgaben aus. Unter "Friend Requests" nimmt der Bot nur an, wer eine höhere Kampfkraft hat als das eigene Konto
(Fynkenflug, 30.12.2026). Alle anderen Anfragen bleiben liegen. Er schreibt niemandem und löscht hier niemanden.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import date
from pathlib import Path

from ..bot import Bot, PopupResult
from ..errors import BotError
from ..vision import Line, Screen, green_blobs

log = logging.getLogger("afkbot")

FILE = "freundesanfragen.json"
OWN_POWER = (0.0, 0.08, 0.15, 0.1)  # unter dem eigenen Bild in der Hauptansicht
POWER = (0.4, 0.61, 0.6, 0.65)
BUTTONS = (0.0, 0.72, 1.0, 0.79)
# Der Knopf mit dem Plus: rechts bei leerer Freundesliste, sonst links neben "Send & Receive"
PLUS_EMPTY = (960, 1632)
PLUS = (118, 1632)
MAX_SUGGESTIONS = 10
MAX_ACCEPTED = 20


def number(text: str) -> int | None:
    """Kampfkraft wie "9316", "9,316", "124K" oder "1.2M"."""
    found = re.fullmatch(r"(\d[\d,]*)(?:\.(\d+))?\s*([KM]?)", text.strip(), re.I)
    if not found:
        return None
    whole, part, unit = found[1].replace(",", ""), found[2] or "", found[3].upper()
    return int(float(f"{whole}.{part or 0}") * {"": 1, "K": 1_000, "M": 1_000_000}[unit])


def _power(screen: Screen, region: tuple[float, float, float, float]) -> int | None:
    left, top, right, bottom = region
    height, width = screen.image.shape[:2]
    values = [
        number(ln.text)
        for ln in screen.lines
        if left * width < ln.x < right * width and top * height < ln.y < bottom * height
    ]
    values = [v for v in values if v is not None]
    return values[0] if len(values) == 1 else None


def _suggested(screen: Screen) -> tuple[Line, int] | None:
    """Der Knopf für einen anderen Vorschlag und wie oft er noch geht."""
    if (hit := screen.find("Suggested", region=BUTTONS, contains=True)) and (
        left := re.search(r"(\d+)\s*/\s*\d+", hit.text)
    ):
        return hit, int(left[1])
    return None


def _friend_button(screen: Screen) -> Line | None:
    return next((ln for ln in screen.find_all("Friend") if ln.x > 540 and 1390 < ln.y < 1510), None)


def requests(screen: Screen) -> list[tuple[tuple[int, int], int]]:
    """Offene Anfragen von oben nach unten: der grüne Haken und die Kampfkraft auf gleicher Höhe.

    Darunter steht bei manchen eine zweite Zahl, die zählt nicht. Plätze vom Bild vom 30.12.2026.
    """
    found = []
    for x, y, *_ in sorted(green_blobs(screen.image), key=lambda blob: blob[1]):
        if not (890 < x < 995 and 600 < y < 1650):
            continue
        powers = [
            v for ln in screen.lines if 280 < ln.x < 430 and abs(ln.y - y) < 25 and (v := number(ln.text))
        ]
        if len(powers) == 1:
            found.append(((x, y), powers[0]))
    return found


def accept(bot: Bot) -> None:
    """Nimmt Anfragen stärkerer Spieler einzeln an. "Agree to All" und "Ignore All" tippt er nie an."""
    bot.goto_overview()
    own = _power(bot.look(), OWN_POWER)
    if own is None:
        log.info("Eigene Kampfkraft nicht lesbar, nehme keine Freundesanfragen an.")
        return
    _open(bot)
    bot.tap(bot.need("Friend Requests"), wait=2.5)
    accepted, before = 0, None
    while accepted < MAX_ACCEPTED:
        screen = bot.look()
        now = requests(screen)
        strong = [point for point, power in now if power > own]
        if not strong or now == before:
            break
        if not bot.tap_point(strong[0], "Friend Requests", wait=2.5):
            break
        if bot.handle_popup() in (PopupResult.DECLINED, PopupResult.COSTS):
            bot.note("Rückfrage beim Annehmen abgelehnt, Bild siehe Ordner debug")
            break
        before = now
        if requests(bot.look()) != now:
            accepted += 1
    if accepted:
        bot.note(f"{accepted} Freundesanfragen von stärkeren Spielern angenommen")


def send(bot: Bot) -> None:
    limit = bot.config["freunde"]["anfragen_pro_tag"]
    if (left := limit - _sent_today(bot.data_dir)) <= 0:
        return
    bot.goto_overview()
    own = _power(bot.look(), OWN_POWER)
    if own is None:
        log.info("Eigene Kampfkraft nicht lesbar, schicke keine Freundesanfragen.")
        return
    _open(bot)
    sent = 0
    for _ in range(MAX_SUGGESTIONS):
        screen = bot.look()
        power = _power(screen, POWER)
        button = _friend_button(screen)
        if button and power is not None and power > own:
            # Vorher zählen: Bricht danach etwas ab, bleibt das Tageslimit trotzdem gültig.
            _save(bot.data_dir, limit - left + sent + 1)
            sent += 1
            if not _ask(bot, button) or sent >= left:
                break
            screen = bot.look()
            if _power(screen, POWER) != power and _friend_button(screen):
                continue  # das Spiel zeigt schon den Nächsten
        if not _next_player(bot, screen):
            break
    if sent:
        bot.note(f"{sent} Freundesanfragen an stärkere Spieler geschickt")
    else:
        log.info("Kein stärkerer Spieler unter den Vorschlägen.")


def _ask(bot: Bot, button: Line) -> bool:
    bot.tap(button, wait=2.5)
    bot.save_debug("freundesanfrage")  # was danach kommt, haben wir noch nicht gesehen
    if bot.handle_popup() in (PopupResult.DECLINED, PopupResult.COSTS):
        bot.note("Rückfrage bei einer Freundesanfrage abgelehnt, Bild siehe Ordner debug")
        return False
    return True


def _next_player(bot: Bot, screen: Screen) -> bool:
    """Zeigt einen anderen Vorschlag. False, wenn das heute nicht mehr geht."""
    more = _suggested(screen)
    if not more or more[1] == 0:
        return False
    bot.tap(more[0], wait=2.5)
    return bot.handle_popup() not in (PopupResult.DECLINED, PopupResult.COSTS)


def _open(bot: Bot) -> None:
    bot.open_menu("Friends", "Social")
    screen = bot.look()
    place = PLUS if screen.find("Send & Receive") else PLUS_EMPTY
    if not bot.tap_point(place, "Friends", "Collection Progress", wait=2.5, sideways=150):
        raise BotError("Die Freundesliste hat sich nicht geöffnet")
    if not bot.wait_for("Add Friends"):
        raise BotError("Die Seite für neue Freunde hat sich nicht geöffnet")


def _sent_today(folder: Path) -> int:
    """Unlesbar zählt als erreicht, damit nie zu viele Anfragen hinausgehen."""
    try:
        state = json.loads((folder / FILE).read_text(encoding="utf-8"))
        return int(state["anzahl"]) if state["tag"] == date.today().isoformat() else 0
    except FileNotFoundError:
        return 0
    except (OSError, ValueError, KeyError, TypeError):
        log.warning("%s ist nicht lesbar, schicke keine Freundesanfragen. Bitte die Datei löschen.", FILE)
        return 10_000


def _save(folder: Path, count: int) -> None:
    text = json.dumps({"tag": date.today().isoformat(), "anzahl": count})
    (folder / FILE).write_text(text, encoding="utf-8")
