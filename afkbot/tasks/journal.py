"""Das Questbuch: Quests auflisten und auswählen, welche verfolgt wird.

Alle Texte und Positionen stammen aus dem echten Spiel vom 27.12.2026.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

import cv2

from ..bot import Bot, PopupResult
from ..errors import BotError
from ..vision import HEIGHT, Line, Screen, green_blobs, matches

log = logging.getLogger("afkbot")

BOOK = (1020, 397)  # Buch mit "!" rechts neben der verfolgten Quest
TRACK_SYMBOL = (slice(1365, 1436), slice(743, 814))  # Raute oder Fragezeichen im Knopf "Track"
TABS = (0, 0.83, 1, 0.87)
HEADER = (0, 0, 0.6, 0.06)
STORY, TOWN = "Story Quests", "Town Quests"
LIST_END = 1540  # darunter liegen die beiden Reiter
MAX_SCROLLS = 8
TELEPORT_QUESTION = "Teleport to the Waystone closest to the target"


@dataclass
class Card:
    title: str
    y: int
    button: tuple[int, int] | None  # None: Diese Quest wird schon verfolgt


def main_tracked(screen: Screen) -> bool:
    """Bei der Hauptquest ist das Symbol im Knopf "Track" orange, bei Nebenquests blau."""
    hue, saturation, value = cv2.split(cv2.cvtColor(screen.image[TRACK_SYMBOL], cv2.COLOR_BGR2HSV))
    return int(((hue >= 8) & (hue <= 22) & (saturation > 130) & (value > 180)).sum()) > 150


def is_open(screen: Screen) -> bool:
    return screen.find(STORY, region=TABS) is not None and screen.find(TOWN, region=TABS) is not None


def cards(screen: Screen) -> list[Card]:
    """Alle Quests im Bild. Der Titel steht knapp unter dem runden grünen Knopf zum Verfolgen."""
    marks = [
        (y, (x, y))
        for x, y, w, h in green_blobs(screen.image)
        if x > 950 and 0.3 * HEIGHT < y < LIST_END and 65 <= w <= 100 and 65 <= h <= 100
    ]
    marks += [
        (ln.y, None)
        for ln in screen.find_all("Tracking", contains=True)
        if ln.x > 800 and 0.3 * HEIGHT < ln.y < LIST_END
    ]
    found = []
    for y, button in sorted(marks, key=lambda mark: mark[0]):
        titles = [
            ln
            for ln in screen.lines
            if ln.left < 300 and 0 <= ln.y - y <= 45 and re.search(r"[A-Za-z]{2}", ln.text)
        ]
        if titles:
            found.append(Card(max(titles, key=lambda ln: len(ln.text)).text, y, button))
    return found


def open_journal(bot: Bot, tab: str) -> None:
    bot.goto_overview()
    for _ in range(3):
        bot.tap_point(BOOK, "Track")
        if bot.wait_until(is_open, timeout=8):
            break
    else:
        raise BotError("Das Questbuch hat sich nicht geöffnet.")
    if tab == TOWN:
        bot.tap(bot.need(TOWN, region=TABS), wait=1.5)
        if not bot.wait_until(lambda s: s.find(TOWN, region=HEADER, contains=True), timeout=6):
            raise BotError("Die Town Quests haben sich nicht geöffnet.")


def scroll_through(bot: Bot, tab: str):
    """Blättert durch die Liste und gibt je Bild die Neben- oder Stadtquests zurück, nie die Hauptquest."""
    open_journal(bot, tab)
    below = tab == TOWN  # In "Story Quests" beginnen die Nebenquests erst unter "Side Quest".
    seen: set[str] = set()
    for _ in range(MAX_SCROLLS):
        screen = bot.look()
        header: Line | None = None if tab == TOWN else screen.find("Side Quest")
        shown = [c for c in cards(screen) if (c.y > header.y if header else below)]
        below = below or header is not None
        yield shown
        if seen and {c.title for c in shown} <= seen:
            return
        seen |= {c.title for c in shown}
        if not below:
            return
        bot.device.swipe(540, 1400, 540, 900, 700)
        bot.sleep(1.5)


def follow(bot: Bot, card: Card) -> None:
    """Verfolgt die Quest. Die Figur läuft danach von selbst los, oft nach der Frage zum Wegstein."""
    if card.button:
        bot.tap(card.button, wait=2)
        screen = bot.wait_until(lambda s: s if s.popup() or s.is_overview() else None, timeout=8)
        if screen and (popup := screen.popup()):
            free = not popup.icon and popup.text.rstrip().endswith("?")
            if free and matches(popup.text, TELEPORT_QUESTION, contains=True):
                bot.tap(popup.confirm, wait=8)
            elif bot.handle_popup(screen) is PopupResult.COSTS:
                raise BotError("Das Spiel fragt nach einer Ausgabe.")
        bot.wait_until(lambda s: s.is_overview(), timeout=20)
    bot.goto_overview()


def follow_main(bot: Bot) -> None:
    """Verfolgt wieder die Hauptquest. Sie steht als Erste im Questbuch, über "Side Quest"."""
    open_journal(bot, STORY)
    screen = bot.look()
    header = screen.find("Side Quest")
    first = next((c for c in cards(screen) if header is None or c.y < header.y), None)
    if first is None:
        bot.save_debug("questbuch", screen)
        raise BotError("Die Hauptquest steht nicht im Questbuch.")
    log.info("Verfolge wieder die Hauptquest: %s", first.title)
    follow(bot, first)
