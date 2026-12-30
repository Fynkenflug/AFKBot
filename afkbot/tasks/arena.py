"""Arena: nutzt nur die täglichen kostenlosen Versuche."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path

from .. import ranks
from ..bot import Bot, PopupResult
from ..errors import BotError
from ..guide.modes import ARENA
from ..vision import HEIGHT, LOWER, WIDTH, Line, Screen, green_blobs
from . import lineup, speed
from .dream_realm import no_attempts_left

log = logging.getLogger("afkbot")

START = ("Challenge", "Continue")
FILE = "arena.json"
REFRESH = re.compile(r"Refresh\D*(\d+)\s*/\s*\d+", re.I)
MAX_REFRESH = 2  # so oft lässt er je Kampf neue Gegner suchen
OPPONENTS_PICTURE, DEFENSE_PICTURE = "arena_gegner", "arena_verteidigung_helden"


def start_button(screen: Screen) -> Line | None:
    """Der Knopf auf dem Startbildschirm. In der Auswahl heißt manchmal ein Gegner "Challenger"."""
    if screen.find("Select Opponent", contains=True):
        return None
    return screen.find(*START, region=LOWER)


def power(text: str) -> float | None:
    """Kampfkraft wie "7391", "26K" oder "1.2M"."""
    found = re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*([KMB]?)", text.strip())
    if not found:
        return None
    number, unit = found[1], found[2]
    # "7,391" ist eine ganze Zahl, "7,3K" eine mit Komma.
    number = number.replace(",", "." if unit else "")
    return float(number) * {"": 1, "K": 1e3, "M": 1e6, "B": 1e9}[unit]


@dataclass(frozen=True)
class Opponent:
    button: tuple[int, int]
    power: float | None = None  # graue Zahl über dem Knopf
    points: int | None = None  # Zahl über dem Namen


def opponents(screen: Screen) -> list[Opponent]:
    """Die Gegner zur Auswahl, von links nach rechts. Plätze gemessen am 26.12.2026."""
    if start_button(screen):
        return []  # noch auf dem Arena-Startbildschirm
    found = []
    for x, y in sorted((x, y) for x, y, _, _ in green_blobs(screen.image) if y > 0.3 * HEIGHT):
        above = [ln for ln in screen.lines if abs(ln.x - x) < 130]
        powers = [v for ln in above if 120 < y - ln.y < 200 and (v := power(ln.text)) is not None]
        points = [
            int(digits)
            for ln in above
            if 235 < y - ln.y < 310 and re.fullmatch(r"\d{3,5}", digits := re.sub(r"[.,\s]", "", ln.text))
        ]
        found.append(Opponent((x, y), powers[0] if powers else None, points[0] if points else None))
    return found


def best_opponent(found: list[Opponent], own: float | None) -> Opponent | None:
    """Der Gegner mit den meisten Punkten unter denen, die schwächer sind (Wunsch von Fynkenflug, 30.12.2026).

    Ein Sieg gegen jemanden mit mehr Punkten bringt selbst mehr Punkte. Ist die eigene Kampfkraft noch nicht
    bekannt oder ist niemand schwächer, kommt None zurück.
    """
    weaker = [o for o in found if own and o.power is not None and o.power < own]
    return max(weaker, key=lambda o: (o.points or 0, -o.power), default=None)


def weakest(found: list[Opponent]) -> Opponent | None:
    """Ist keine Zahl lesbar, nimmt er den linken, dort steht meist der schwächste."""
    known = [o for o in found if o.power is not None]
    if known:
        return min(known, key=lambda o: o.power)
    return next((o for o in found if o.button[0] < 0.4 * WIDTH), None)


def _choose(bot: Bot) -> Opponent:
    own = _own_power(bot.data_dir)
    for attempt in range(MAX_REFRESH + 1):
        found = bot.wait_until(opponents, timeout=10)
        if not found:
            raise BotError("Kein Arena-Gegner erkannt.")
        _picture_once(bot, OPPONENTS_PICTURE)
        if best := best_opponent(found, own):
            log.info(
                "Greife an: %s Punkte, Kampfkraft %.0f gegen unsere %.0f.",
                best.points or "?",
                best.power,
                own,
            )
            return best
        if own is None or attempt == MAX_REFRESH or not _refresh(bot):
            break
    if chosen := weakest(found):
        log.info("Greife den schwächsten von %d Gegnern an, Kampfkraft %.0f.", len(found), chosen.power or 0)
        return chosen
    raise BotError("Kein Arena-Gegner erkannt.")


def _refresh(bot: Bot) -> bool:
    """Holt drei neue Gegner, solange "Refresh: 6/6" noch Versuche zeigt. Kostet es etwas, lehnt er ab."""
    screen = bot.look()
    hit = next((ln for ln in screen.lines if REFRESH.search(ln.text)), None)
    if hit is None or int(REFRESH.search(hit.text)[1]) == 0 or bot.price_near(screen, (hit.x, hit.y)):
        return False
    log.info("Alle Gegner sind stärker, lasse neue suchen.")
    bot.tap(hit, wait=2.5)
    return bot.handle_popup() is PopupResult.NONE


def _own_power(folder: Path) -> float | None:
    """Kampfkraft unseres Teams beim letzten Arena-Kampf. In der Auswahl der Gegner steht sie nicht."""
    try:
        return float(json.loads((folder / FILE).read_text(encoding="utf-8"))["kampfkraft"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _remember_power(bot: Bot) -> None:
    """In der Aufstellung steht oben links die eigene Kampfkraft, zum Beispiel "25,269"."""
    lines = [ln for ln in bot.look().lines if ln.y < 110 and ln.x < 330]
    if value := next((v for ln in lines if (v := power(ln.text))), None):
        (bot.data_dir / FILE).write_text(json.dumps({"kampfkraft": value}), encoding="utf-8")


def _picture_once(bot: Bot, name: str) -> None:
    if not list(bot.debug_dir.glob(f"*_{name}.png")):
        bot.save_debug(name)


def _show_defense(bot: Bot) -> None:
    """Sieht unter "Formation" einmal nach Verteidigung und Karte und ändert dort nichts.

    Das Bild vom Reiter "Heroes" fehlt noch. Erst damit kann der Bot lernen, das Team einzustellen (Plan 39).
    """
    if list(bot.debug_dir.glob(f"*_{DEFENSE_PICTURE}.png")):
        return
    button = bot.look().find("Formation", region=LOWER)
    if button is None:
        return
    bot.tap(button, wait=4)
    _report_defense(bot)
    if (tab := bot.look().find("Heroes")) and bot.look().find("Save", region=LOWER):
        bot.tap(tab, wait=2)
    bot.save_debug(DEFENSE_PICTURE)
    for _ in range(3):
        if bot.look().find("Challenge", region=LOWER) and _ready(bot.look()):
            return
        if bot.handle_popup() is PopupResult.NONE:
            bot.back(wait=2.5)


def _report_defense(bot: Bot) -> None:
    """Oben steht die Karte, oben rechts die Kampfkraft, zum Beispiel "Arena I" und "25,269" (30.12.2026)."""
    top = [ln for ln in bot.look().lines if ln.y < 110]
    card = next((ln.text for ln in top if ln.text.startswith("Arena") and 400 < ln.x < 700), None)
    value = next((v for ln in top if ln.x > 800 and (v := power(ln.text))), None)
    if not card or not value:
        return
    text = f"Verteidigung: Karte {card}, Kampfkraft {value:.0f}"
    own = _own_power(bot.data_dir)
    if own and value < 0.9 * own:
        text += f". Unser Team hat {own:.0f}, bitte unter 'Formation' das stärkere Team aufstellen"
    bot.note(text)


def _ready(screen: Screen) -> bool:
    return bool(start_button(screen) or screen.find("Select Opponent", contains=True))


def _open(bot: Bot) -> None:
    bot.open_battle_mode("Arena")
    for _ in range(2):  # wöchentliche Hinweise schließen
        if not bot.wait_for("Weekly Rewards", "Arena Master", contains=True, timeout=4):
            break
        bot.tap_point((380, 1890), "Weekly Rewards", "Arena Master", wait=2.5)

    if bot.wait_until(_ready):
        bot.save_debug("arena_start")  # für den genauen Platz fehlt noch ein Bild


def run(bot: Bot) -> None:
    _open(bot)
    _show_defense(bot)
    fights, rank = 0, None
    while fights < bot.config["arena"]["max_kaempfe"]:
        if not bot.wait_until(_ready):
            raise BotError("Arena-Startbildschirm nicht gefunden.")
        screen = bot.look()
        if button := start_button(screen):  # sonst ist die Auswahl schon offen
            if no_attempts_left(screen):
                break
            bot.tap(button, wait=2.5)
            answer = bot.handle_popup()
            if answer is PopupResult.COSTS:
                break
            if answer is PopupResult.DECLINED:
                raise BotError("In der Arena kam ein unbekanntes Popup, Bild siehe Ordner debug.")
        bot.tap(_choose(bot).button, wait=2.5)
        rank = _fight(bot) or rank
        fights += 1
        log.info("Arena: Kampf %d beendet.", fights)
    bot.note(f"{fights} Kämpfe")
    if rank:
        bot.note(ranks.remember(bot.data_dir, ranks.ARENA, rank))


def _fight(bot: Bot) -> str | None:
    """Bestreitet einen Kampf und gibt den Rang vom Ergebnis zurück, falls er lesbar ist."""
    bot.need("Battle", region=LOWER)
    bot.save_debug("arena_kampf")
    lineup.prepare(bot, ARENA)
    _remember_power(bot)
    bot.tap(bot.need("Battle", region=LOWER), wait=3)
    end, rank = bot.clock() + 240, None
    while bot.clock() < end:
        screen = bot.look()
        # Nach dem Ergebnis kommt manchmal noch "Tier Promotion", auch mit "Tap to close" (27.12.2026).
        if done := screen.find("Tap to close", "Next", region=LOWER):
            rank = ranks.arena_rank(screen) or rank
            bot.tap(done, wait=3)
            continue
        if bot.handle_popup(screen) is not PopupResult.NONE:
            continue
        if _ready(screen):
            return rank
        if skip := screen.find("Skip"):
            bot.tap(skip, wait=2)
        else:
            speed.watch(bot, screen, 2)
    raise BotError("Der Arena-Kampf wurde nicht fertig.")
