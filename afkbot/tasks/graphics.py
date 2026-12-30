"""Stellt die Grafik im Spiel einmal auf sparsam (Plan 29, Wunsch von Fynkenflug).

Alle Texte und Plätze stammen aus dem echten Spiel (Bilder vom 29.12.2026). "Quality" stellt Auflösung,
Kantenglättung, Umgebung und Effekte mit um. Im Reiter "Battle" schaltet er dazu die Animation der Ultimates aus.
Der grüne Knopf "Reset" und die Kontoseite bleiben unberührt.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

import cv2

from ..bot import Bot, PopupResult
from ..errors import BotError, DeviceError
from ..vision import Line, Screen

log = logging.getLogger("afkbot")

FILE = "grafik.json"
MAX_TRIES = 3  # klappt es so oft nicht, versucht er es von allein nicht mehr
AVATAR = (80, 90)
GEAR_ABOVE = 48  # das Zahnrad steht so weit über "Settings"
TABS = (0.0, 0.12, 1.0, 0.16)
VALUES_LEFT = 600  # rechts davon stehen die Werte, links ihre Namen
# Reihenfolge wie auf der Seite. "Quality" sieht man erst nach dem Wischen.
WANTED = (("Frame Rate Cap", "30"), ("Power Mode", "Balanced"), ("Quality", "Energy Saver"))


def run(bot: Bot) -> None:
    _open(bot)
    changed = [f"{name}: {value}" for name, value in WANTED if _set(bot, name, value)]
    bot.save_debug("grafik")
    _remember(bot.data_dir, _state(bot.data_dir) | {"fertig": True})
    if _no_animations(bot):
        changed.append("Ultimate-Animation: aus")
    _remember(bot.data_dir, {"fertig": True, "kampf": True})
    bot.note(f"Grafik umgestellt, {', '.join(changed)}" if changed else "Die Grafik steht schon auf sparsam")
    bot.goto_overview()


def once(bot: Bot) -> None:
    """Am Anfang eines Laufs, bis es einmal geklappt hat. Ein Fehler hier hält den Lauf nicht auf."""
    state = _state(bot.data_dir)
    if not bot.config["grafik"]["automatisch"] or state.get("kampf"):
        return
    tries = state.get("versuche", 0)
    if tries >= MAX_TRIES or not bot.look().is_overview():
        return
    log.info("Stelle einmal die Grafik im Spiel auf sparsam.")
    _remember(bot.data_dir, {**state, "versuche": tries + 1})
    try:
        if state.get("fertig"):  # vor dem 30.12.2026 umgestellt, was der Mensch seitdem geändert hat, bleibt
            open_settings(bot, "Battle")
            _no_animations(bot)
            _remember(bot.data_dir, {"fertig": True, "kampf": True})
            bot.goto_overview()
        else:
            run(bot)
    except DeviceError:
        raise
    except BotError as error:
        log.warning("Grafik nicht umgestellt: %s", error)
        bot.save_debug("grafik_fehler")
        bot.goto_overview()
    bot.notes.clear()


def _open(bot: Bot) -> None:
    open_settings(bot, "Graphics")
    if not bot.wait_for("Frame Rate Cap", contains=True):
        raise BotError("Die Grafikeinstellungen haben sich nicht geöffnet")


def open_settings(bot: Bot, name: str) -> None:
    """Öffnet über das eigene Profil die Einstellungen und dort den Reiter name."""
    bot.goto_overview()
    # Daneben steht "1st Purchase", deshalb zählt ein Preisschild nur dicht am eigenen Bild.
    if not bot.tap_point(AVATAR, "Battle Modes", wait=3, sideways=100):
        raise BotError("Das eigene Profil ließ sich nicht öffnen")
    if not bot.wait_for("Namecard"):
        raise BotError("Das eigene Profil hat sich nicht geöffnet")
    gear = bot.need("Settings", region=(0.8, 0, 1, 0.5))
    bot.tap((gear.x, gear.y - GEAR_ABOVE), wait=3)
    # Der erste Reiter kann die Kontoseite sein. look() ginge dort zurück. Hier wird nur der Reiter angetippt.
    for _ in range(5):
        if tab := bot._look().find(name, region=TABS):
            bot.tap(tab, wait=2)
            return
        bot.sleep(1)
    raise BotError(f"Der Reiter '{name}' fehlt in den Einstellungen")


def _never(screen: Screen) -> Line | None:
    """Der Wert "Never" in der Reihe unter "Play Ultimate Animation"."""
    row = screen.find("Play Ultimate Animation")
    return row and next((ln for ln in screen.find_all("Never") if 60 < ln.y - row.y < 140), None)


def _chosen(screen: Screen, option: Line) -> bool:
    """Der gewählte Wert steht auf grünem Grund. Gemessen über der Schrift."""
    hue, saturation, _ = cv2.cvtColor(screen.image[option.y - 26 : option.y - 25, option.x : option.x + 1],
                                      cv2.COLOR_BGR2HSV)[0, 0]  # fmt: skip
    return 45 <= hue <= 75 and saturation > 70


def _no_animations(bot: Bot) -> bool:
    """Schaltet im Reiter "Battle" die Animation der Ultimates aus, das spart Zeit im Kampf (Fynkenflug, 30.12.2026).

    False: Sie war schon aus.
    """
    if not bot.look().find("Play Ultimate Animation"):
        bot.tap_text("Battle", region=TABS, timeout=5, wait=2)
    option = bot.wait_until(_never, timeout=6)
    if option is None:
        raise BotError("'Play Ultimate Animation' ist in den Einstellungen nicht zu finden")
    if _chosen(bot.look(), option):
        return False
    bot.tap(option, wait=2)
    bot.save_debug("grafik_kampf")
    if not _chosen(bot.look(), option):
        raise BotError("Die Animation der Ultimates ließ sich nicht ausschalten")
    return True


def _value(screen: Screen, name: str) -> Line | None:
    """Der Wert rechts neben einer Einstellung. Hinter dem Namen liest der Bot oft noch ein Zeichen mit."""
    row = next(
        (ln for ln in screen.lines if ln.x < VALUES_LEFT and re.match(name + r"\W*\w?$", ln.text)), None
    )
    if row is None:
        return None
    return next((ln for ln in screen.lines if ln.x > VALUES_LEFT and abs(ln.y - row.y) < 30), None)


def _is(line: Line, wanted: str) -> bool:
    return re.match(re.escape(wanted) + r"(?!\w)", line.text) is not None


def _set(bot: Bot, name: str, wanted: str) -> bool:
    """Stellt einen Wert ein. False: Er stand schon richtig."""
    for _ in range(4):
        if value := _value(bot.look(), name):
            break
        bot.device.swipe(300, 1400, 300, 700, 900)
        bot.sleep(1.5)
    else:
        raise BotError(f"'{name}' ist in den Grafikeinstellungen nicht zu finden")
    if _is(value, wanted):
        return False
    bot.tap(value)
    option = bot.wait_until(
        lambda s: next(
            (ln for ln in s.lines if ln.x > VALUES_LEFT and abs(ln.y - value.y) > 40 and _is(ln, wanted)),
            None,
        ),
        timeout=5,
    )
    if option is None:
        bot.back()
        raise BotError(f"'{wanted}' gibt es bei '{name}' nicht")
    bot.tap(option, wait=3)
    screen = bot.look()
    if bot.handle_popup(screen) is not PopupResult.NONE:
        screen = bot.look()
    now = _value(screen, name)
    if now is None or not _is(now, wanted):
        raise BotError(f"'{name}' steht nach dem Umstellen nicht auf '{wanted}'")
    return True


def _state(folder: Path) -> dict:
    try:
        state = json.loads((folder / FILE).read_text(encoding="utf-8"))
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}


def _remember(folder: Path, state: dict) -> None:
    try:
        (folder / FILE).write_text(json.dumps(state), encoding="utf-8")
    except OSError as error:
        log.warning("Der Stand der Grafik ließ sich nicht merken: %s", error)
