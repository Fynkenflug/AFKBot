"""Löscht Freunde, die lange nicht mehr im Spiel waren (Plan 24, Wunsch von Fynkenflug).

In der Freundesliste steht rechts bei jedem, wann er zuletzt da war, zum Beispiel "6h ago". Die drei Punkte
darunter öffnen ein Menü mit "Delete" und "Block", danach fragt das Spiel "Do you want to unfriend this
player?" (Bilder vom 30.12.2026). Gelöscht wird nur, wenn die Zeit sicher in Tagen zu lesen ist, das Menü
beim richtigen Freund aufgeht und die Frage genau stimmt. In den Vorgaben ist es aus. Namen stehen weder im
Protokoll noch in einer Datei.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from ..bot import Bot
from ..errors import BotError
from ..vision import Line, Screen, matches, normalize

log = logging.getLogger("afkbot")

FILE = "freunde-geloescht.json"
QUESTION = "Do you want to unfriend this player?"
MIN_DAYS = 7  # kürzer lässt sich inaktiv_tage nicht einstellen
MAX_PAGES = 60
LIST = (430, 1530)  # Höhe der Liste
DOTS = (-174, 80)  # die drei Punkte, gesehen von der Zeit aus
SWIPE = (540, 1350, 540, 900, 1200)


@dataclass(frozen=True)
class Friend:
    name: str
    days: int
    seen: Line


def days_ago(text: str) -> int | None:
    """Tage seit dem letzten Besuch. None: nicht sicher lesbar, dann bleibt der Freund."""
    found = re.fullmatch(r"(\d{1,4})\s*([mhd])\s*ago", text.strip(), re.I)
    if not found:
        return None
    return int(found[1]) if found[2].lower() == "d" else 0


def friends(screen: Screen) -> list[Friend]:
    found = []
    for line in screen.lines:
        days = days_ago(line.text)
        if days is None or line.x < 850 or not LIST[0] < line.y < LIST[1] or line.score < 0.9:
            continue
        names = [ln for ln in screen.lines if 200 < ln.x < 800 and abs(ln.y - line.y) < 25]
        if len(names) == 1:  # ohne lesbaren Namen ist "behalten" nicht zu prüfen
            found.append(Friend(re.sub(r"<.*", "", names[0].text).strip(), days, line))
    return found


def _kept(name: str, keep: list[str]) -> bool:
    """Lieber einen zu viel behalten: Es reicht, wenn der Name darin vorkommt oder fast gleich ist."""
    if not normalize(name):
        return True  # nur Zeichen, die der Bot nicht vergleichen kann
    return any(matches(name, k, contains=True) or matches(k, name, contains=True) for k in keep)


def _inactive(bot: Bot, screen: Screen) -> list[Friend]:
    cfg = bot.config["freunde"]
    limit = max(MIN_DAYS, cfg["inaktiv_tage"])
    return [f for f in friends(screen) if f.days >= limit and not _kept(f.name, cfg["behalten"])]


def preview(bot: Bot) -> None:
    """Zählt nur."""
    _open(bot)
    seen: dict[str, int] = {}
    inactive: set[str] = set()
    for screen in _pages(bot):
        seen |= {f.name: f.days for f in friends(screen)}
        inactive |= {f.name for f in _inactive(bot, screen)}
    days = max(MIN_DAYS, bot.config["freunde"]["inaktiv_tage"])
    bot.note(f"{len(seen)} Freunde gelesen, {len(inactive)} davon seit mindestens {days} Tagen nicht da")


def run(bot: Bot) -> None:
    limit = bot.config["freunde"]["loeschen_pro_tag"]
    left = limit - _deleted_today(bot.data_dir)
    if left <= 0:
        return
    _open(bot)
    deleted = 0
    for screen in _pages(bot):
        while deleted < left and (found := _inactive(bot, screen)):
            _delete(bot, found[0], limit - left + deleted + 1)
            deleted += 1
            bot.note(f"Einen Freund gelöscht, der {found[0].days} Tage nicht da war")
            screen = bot.look()
        if deleted >= left:
            break


def _delete(bot: Bot, friend: Friend, number: int) -> None:
    """number: der wievielte heute. Jede Abweichung ist ein Fehler. Dann ist noch nichts gelöscht."""
    line = friend.seen
    if not bot.tap_point((line.x + DOTS[0], line.y + DOTS[1]), "Collection Progress", wait=1.5):
        raise BotError("Die Freundesliste ist nicht mehr offen")
    screen = bot.look()
    same = any(f.name == friend.name and abs(f.seen.y - line.y) < 15 for f in friends(screen))
    entries = [ln for ln in screen.find_all("Delete") if 700 < ln.x < 950 and abs(ln.y - line.y) < 330]
    if not same or len(entries) != 1:
        bot.save_debug("freund_loeschen", screen)
        bot.back()
        raise BotError("Das Menü neben dem Freund sieht anders aus als erwartet")
    bot.tap(entries[0], wait=2)
    popup = bot.look().popup()
    question = popup.text if popup else ""
    question = re.sub(r"Don'?t remind me today\.?", "", question, flags=re.I).strip()
    if popup is None or popup.icon or popup.faint or not matches(question, QUESTION):
        bot.save_debug("freund_loeschen")
        if popup and popup.cancel:
            bot.tap(popup.cancel)
        else:
            bot.back()
        raise BotError("Die Rückfrage beim Löschen eines Freundes sieht anders aus als erwartet")
    _save(bot.data_dir, number)  # vorher zählen, damit das Tageslimit auch nach einem Abbruch gilt
    bot.tap(popup.confirm, wait=2.5)
    if any(f.name == friend.name for f in friends(bot.look())):
        bot.save_debug("freund_loeschen")
        raise BotError("Der Freund steht nach dem Löschen noch in der Liste")


def _pages(bot: Bot):
    """Blättert durch die Liste, bis nichts Neues mehr kommt."""
    last: list[str] = []
    for _ in range(MAX_PAGES):
        screen = bot.look()
        yield screen
        names = [f.name for f in friends(bot.look())]
        if not names or names == last:
            return
        last = names
        bot.device.swipe(*SWIPE)
        bot.sleep(1.5)


def _open(bot: Bot) -> None:
    bot.open_menu("Friends", "Social")
    if not bot.wait_for("Collection Progress", contains=True):
        raise BotError("Die Freundesliste hat sich nicht geöffnet")


def _deleted_today(folder: Path) -> int:
    """Unlesbar zählt als erreicht, damit nie zu viele gelöscht werden."""
    try:
        state = json.loads((folder / FILE).read_text(encoding="utf-8"))
        return int(state["anzahl"]) if state["tag"] == date.today().isoformat() else 0
    except FileNotFoundError:
        return 0
    except (OSError, ValueError, KeyError, TypeError):
        log.warning("%s ist nicht lesbar, lösche keine Freunde. Bitte die Datei löschen.", FILE)
        return 10_000


def _save(folder: Path, count: int) -> None:
    (folder / FILE).write_text(
        json.dumps({"tag": date.today().isoformat(), "anzahl": count}), encoding="utf-8"
    )
