"""Tägliche Belohnungen."""

from __future__ import annotations

import logging
import re

import cv2
import numpy as np

from ..bot import Bot, PopupResult
from ..errors import BotError
from ..vision import BAR, LOWER, Screen
from . import friend_cleanup, friend_requests, hourglass, stages

log = logging.getLogger("afkbot")

CHEST = (520, 1420)
TITLE = (0.0, 0.0, 1.0, 0.1)
MAX_LETTERS = 10
MAX_FLIPS = 30
LETTER_BELOW = 60  # so weit unter dem Ausrufezeichen steht der Titel des Briefs

# Nur genau diese Beschriftungen gelten als kostenlos.
CLAIM_LABELS = ("Claim All", "Quick Claim", "Claim", "Collect All", "Collect")


def claim_visible(bot: Bot, limit: int = 8) -> int:
    """Tippt auf sichtbare Abholen-Knöpfe, bis keiner mehr übrig ist. Nie neben einem Preis."""
    claimed = 0
    tried: set[tuple[int, int]] = set()
    for _ in range(limit):
        screen = bot.look()
        if screen.find("Saved Attempts", contains=True):
            break  # dort kostet ein "Claim All" Diamanten, siehe hourglass.claim_saved
        hits = [h for label in CLAIM_LABELS for h in screen.find_all(label)]
        hits = [h for h in hits if not bot.price_near(screen, (h.x, h.y))]
        # Ausgegraute Knöpfe bleiben stehen: jede Stelle nur einmal antippen.
        hit = next((h for h in hits if (h.x // 30, h.y // 30) not in tried), None)
        if hit is None:
            break
        tried.add((hit.x // 30, hit.y // 30))
        bot.tap(hit, wait=2)
        claimed += 1
        after = bot.look()
        close = after.find("Tap to close", contains=True)
        if bot.handle_popup(after) is PopupResult.NONE and close:
            bot.tap(close)
    return claimed


def _chest_seconds(screen: Screen) -> int | None:
    """Unter der Truhe steht, wie lange sie schon sammelt. Direkt nach dem Abholen ist das fast null."""
    for line in screen.lines:
        if 1400 < line.y < 1600 and (m := re.fullmatch(r"(\d{1,2}):(\d{2}):(\d{2})", line.text.strip())):
            return int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3])
    return None


def _collect_chest(bot: Bot) -> bool:
    """Holt die Truhe genau einmal ab.

    Ein zweiter Tipp folgt nur, wenn der erste nachweislich nicht ankam: Dann läuft die Zeit
    unter der Truhe einfach weiter.
    """
    for _ in range(2):
        if not bot.tap_point(CHEST, *hourglass.AFK_SCREEN, wait=2):
            raise BotError("Der Bildschirm mit den AFK-Belohnungen sieht anders aus als erwartet.")
        if bot.close_reward(timeout=2):
            return True
        screen = bot.look()
        seconds = _chest_seconds(screen)
        if seconds is None:  # vermutlich liegt noch das Belohnungsfenster davor
            bot.save_debug("truhe", screen)
            return False
        if seconds < 60:
            return True
    bot.save_debug("truhe")
    return False


def afk_rewards(bot: Bot) -> None:
    hourglass.open_afk_screen(bot)
    stages.claim_card(bot)
    if _collect_chest(bot):
        bot.note("AFK-Belohnungen abgeholt")
    else:
        bot.note("Unklar, ob die AFK-Belohnungen abgeholt sind, Bild siehe Ordner debug")
        if not hourglass.reserved_for_evening(bot.data_dir):
            hourglass.open_afk_screen(bot)  # schließt, was noch vor der Sanduhr liegt
    hourglass.claim_saved(bot)
    if hourglass.reserved_for_evening(bot.data_dir):
        log.info("Die Sanduhr bleibt für das Tagesende.")
    elif used := hourglass.use_free(bot, limit=3):
        bot.note(f"Sanduhr {used} Mal kostenlos benutzt")


def friends(bot: Bot) -> None:
    bot.open_menu("Friends", "Social")  # im Menü heißt es "Social", die Seite dahinter "Friends" (29.12.2026)
    if not bot.wait_for("Friends", region=TITLE, contains=True, timeout=5):
        bot.tap_text("Friends", region=BAR, timeout=2, wait=2.5)
    if bot.tap_text("Send & Receive", timeout=6):
        bot.close_reward()
    elif bot.look().find("Add new friends now", contains=True):
        bot.note("Noch keine Freunde im Spiel, deshalb gibt es keine Freundschaftspunkte")
    else:
        log.info("Freundschaftspunkte waren schon abgeholt.")
    if bot.config["freunde"]["annehmen"]:
        friend_requests.accept(bot)
    if bot.config["freunde"]["anfragen"]:
        friend_requests.send(bot)
    if bot.config["freunde"]["loeschen"]:
        friend_cleanup.run(bot)


def mail(bot: Bot) -> None:
    bot.open_menu("Mail")
    if bot.tap_text("Read All", timeout=6):
        bot.close_reward()
    else:
        log.info("Keine neue Post.")
    if opened := _open_letters(bot):
        bot.note(f"{opened} Briefe einzeln geöffnet")


def _letter_list(screen: Screen) -> bool:
    ground = screen.image[1640:1700, 440:1000].min(axis=2)
    return bool(np.median(ground) > 200) and screen.find("Read All", region=LOWER) is not None


def unread_letters(screen: Screen) -> list[int]:
    """Höhe der roten Ausrufezeichen rechts oben an ungelesenen Briefen.

    Nur in der Liste selbst: Liegt ein Brief davor, ist sie abgedunkelt.
    """
    if not _letter_list(screen):
        return []
    hue, saturation, value = cv2.split(cv2.cvtColor(screen.image[330:1640, 1000:1055], cv2.COLOR_BGR2HSV))
    red = ((hue < 22) & (saturation > 150) & (value > 200)).astype(np.uint8)
    _, _, stats, centers = cv2.connectedComponentsWithStats(red)
    # Gemessen am 29.12.2026: 37 breit, 36 bis 41 hoch
    return [
        330 + int(center[1])
        for (_, _, w, h, _), center in zip(stats[1:], centers[1:], strict=True)
        if 28 <= w <= 48 and 28 <= h <= 48
    ]


def _open_letters(bot: Bot) -> int:
    """Manche Briefe lässt "Read All" aus, etwa den zur Begrüßung mit 30 Einladungen (29.12.2026)."""
    tried: list[int] = []
    for _ in range(MAX_LETTERS):
        letter = next((y for y in unread_letters(bot.look()) if all(abs(y - t) > 60 for t in tried)), None)
        if letter is None:
            break
        tried.append(letter)
        if not bot.tap_point((650, letter + LETTER_BELOW), "Read All", wait=3):
            break
        bot.save_once("brief")
        claim_visible(bot, limit=2)
        for _ in range(2):
            screen = bot.look()
            if screen.is_overview():
                return len(tried)
            if _letter_list(screen):
                break
            bot.back()
    return len(tried)


def reached_rewards(screen: Screen) -> list[tuple[int, int]]:
    """Belohnungen der Punkteleiste, für die die Punkte schon reichen.

    Links stehen die eigenen Punkte, unter jeder Belohnung die nötigen.
    """
    numbers = [(int(ln.text), ln) for ln in screen.lines if re.fullmatch(r"\d{1,3}", ln.text)]
    points = next((n for n, ln in numbers if ln.x < 140 and 150 < ln.y < 250), None)
    if points is None:
        return []
    needed = {n: ln.x for n, ln in numbers if n in (20, 40, 60, 80) and ln.x > 140 and 255 < ln.y < 310}
    needed |= {n: ln.x for n, ln in numbers if n == 100 and ln.x > 750 and 330 < ln.y < 390}
    return [(x, 180) for n, x in sorted(needed.items()) if n <= points]


def quests(bot: Bot) -> None:
    bot.open_menu("Quests")
    claim_visible(bot)
    for point in reached_rewards(bot.look()):
        if not bot.tap_point(point, "Daily Quests", wait=2):
            break
        bot.close_reward(timeout=2)
    growth_trials(bot)
    lucky_flip(bot)


def growth_trials(bot: Bot) -> None:
    """Holt fertige Growth Trials ab. "Go" tippt der Bot nicht an."""
    screen = bot.look()
    if not screen.find("Daily Quests", region=TITLE):
        return
    entry = screen.find("Growth Trials", region=LOWER)
    if entry is None:
        log.info("'Growth Trials' nicht gefunden, Bild siehe Ordner debug.")
        bot.save_debug("growth_trials", screen)
        return
    bot.tap(entry, wait=2)
    # Der Name steht auch in der Leiste. Sicher offen ist die Seite erst, wenn der alte Titel weg ist.
    if not bot.wait_until(lambda s: s.lines and not s.find("Daily Quests", region=TITLE), timeout=6):
        log.info("'Growth Trials' ging nicht auf.")
        return
    if claimed := claim_visible(bot):
        bot.note(f"{claimed} Knöpfe bei Growth Trials angetippt")
    else:
        bot.note("Bei Growth Trials war nichts fertig")


def lucky_flip(bot: Bot) -> None:
    """Benutzt alle Schlüssel. Was am Montag übrig ist, verfällt (Wiki zu Lucky Flip, Stand 11/2026)."""
    entry = bot.look().find("Lucky Flip", region=BAR)
    if entry is None:
        return
    bot.tap(entry, wait=2.5)
    if not bot.wait_for("Lucky Flip", region=TITLE, timeout=6):
        log.info("'Lucky Flip' ging nicht auf.")
        return
    screen = bot.look()
    if screen.find("All Blessings are maxed out", contains=True):
        log.info("Lucky Flip ist fertig, am Ende der Woche gibt es die Belohnung.")  # Bild vom 01.01.2027
        return
    start = keys = lucky_keys(screen)
    if start is None:
        bot.save_debug("lucky_flip")
        bot.note("Bei Lucky Flip sind keine Schlüssel zu lesen, vielleicht wartet dort eine Belohnung")
        return
    for _ in range(MAX_FLIPS):
        if not keys:
            break
        left = _flip(bot)
        if left is None or left >= keys:
            break
        keys = left
    if start > keys:
        bot.note(f"{start - keys} Schlüssel bei Lucky Flip benutzt")


def _flip(bot: Bot) -> int | None:
    """Einmal "Tap to Use Keys". Gibt zurück, wie viele Schlüssel übrig sind. None: Es geht nicht weiter."""
    screen = bot.look()
    button = screen.find("Tap to Use Keys", region=LOWER)
    if button is None or bot.price_near(screen, (button.x, button.y)):
        return None
    bot.tap(button, wait=4)
    if bot.handle_popup() in (PopupResult.DECLINED, PopupResult.COSTS):
        return None
    for _ in range(5):
        if not bot.close_reward(timeout=2):
            break
    if not bot.wait_until(lambda s: lucky_keys(s) is not None, timeout=4):
        # Zufallsereignis mit Auswahl: Wie das aussieht, haben wir noch nicht gesehen.
        bot.save_debug("lucky_flip")
        bot.note("Lucky Flip möchte eine Auswahl, bitte selbst ansehen. Bild siehe Ordner debug")
        return None
    return lucky_keys(bot.look())


def lucky_keys(screen: Screen) -> int | None:
    """Unter dem Knopf steht "Remaining: 80"."""
    if screen.find("Lucky Flip", region=TITLE) is None:
        return None
    for line in screen.lines:
        if line.y > 1600 and (found := re.match(r"Remaining\D*(\d+)", line.text)):
            return int(found[1])
    return None


def events(bot: Bot) -> None:
    bot.open_menu("Events")
    bot.note(f"{claim_visible(bot)} Event-Knöpfe angetippt")
