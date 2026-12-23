"""Beschwörungsfenster ansehen, ohne zu beschwören.

Der Bot öffnet nur "Mystical House" und darin "Noble Tavern" und speichert beide Bildschirme.
Erst mit diesen Bildern lässt sich prüfen, wann eine Beschwörung kostenlos ist.
"""

from __future__ import annotations

from ..bot import Bot
from ..errors import NotAvailable

MYSTICAL_HOUSE = (310, 1830)


def preview(bot: Bot) -> None:
    bot.open_from_overview(MYSTICAL_HOUSE, "Mystical House", "Mystical")
    screen = bot.look()
    bot.save_debug("mystical_house", screen)
    try:
        tavern = screen.find("Noble Tavern", contains=True)
        if tavern is None or bot.price_near(screen, (tavern.x, tavern.y)):
            raise NotAvailable("'Noble Tavern' nicht gefunden, Bild vom Mystical House siehe Ordner debug")
        bot.tap(tavern, wait=5)
        bot.save_debug("beschwoeren_vorschau")
        bot.note("Beschwörungsfenster gespeichert, nichts beschworen")
    finally:
        bot.goto_overview()
