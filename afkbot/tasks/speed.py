"""Schaltet im Kampf die höchste freigeschaltete Geschwindigkeit ein (Plan 36, Wunsch von Fynkenflug).

Unten rechts stehen im Kampf zwei runde Knöpfe: "x4" und "x2". Eingeschaltet sind sie orange, ausgeschaltet
grau mit weißer Schrift, gesperrt dunkel und durchgestrichen (Bilder vom 30.12.2026). Lesen kann die
Texterkennung sie nicht. Der Bot erkennt sie an der Form von "x2" und an der Farbe. Steht dort nichts davon,
tippt er nichts an.

Wie "x4" freigeschaltet aussieht, haben wir noch nicht gesehen. Der Bot nimmt an: genau wie "x2".
"""

from __future__ import annotations

import logging
from collections.abc import Container

import cv2
import numpy as np

from ..bot import Bot, PopupResult
from ..vision import Screen

WATCH_SECONDS = 25  # so lange wartet er im Kampf, ohne Texte zu lesen
log = logging.getLogger("afkbot")

X4 = (793, 1509)
X2 = (897, 1509)
RADIUS = 41
RIGHT = (0.75, 0.0, 1.0, 0.9)
ON, OFF, LOCKED = "an", "aus", "gesperrt"
# Weiße Schrift "x2", je Zeile 51 Punkte, oben links bei SHAPE_AT
X2_SHAPE = """
0000000000000 00000001ffc00 00000007fff80 0000000ffffc0 0000001fdffe0 0000003f03ff0 0000007c01ff8 0000007801ff8 0000007801ff8 000000f801ff8 000000f001ffc 0000006001ffc 0000000001ffc 0000000001ff8 0000000001ff8 0000000003ff0 0000000003ff0 0000000007fe0 000000000ff80 000000001ff80 000000003fe00 1ff1f0007fc00 0ff1e000ff000 0ff1c003fe000 07f98003f801c 03ff0007e003c 01fe001fc007c 00fe001fe00fc 007f003fffff8 007f807fffff8 003fc0ffffff8 007fc0ffffff8 00c7e0ffffff8 0187f0ffffff0 0383f9ffffff0 0fe7ffffffff0 1fffffffffff0 0000000000000
"""
SHAPE_WIDTH = 51
SHAPE_AT = (873, 1489)
SHAPE_MATCH = 0.7


def _shape() -> np.ndarray:
    rows = [[int(b) for b in f"{int(r, 16):0{SHAPE_WIDTH}b}"] for r in X2_SHAPE.split()]
    return np.array(rows, np.uint8) * 255


def shape_score(screen: Screen) -> float:
    """Wie gut die Schrift "x2" an ihrem Platz zu sehen ist. Hell und dunkel spielt dabei keine Rolle."""
    shape = _shape()
    (x, y), (height, width) = SHAPE_AT, shape.shape
    area = screen.image[y - 3 : y + height + 3, x - 3 : x + width + 3].max(axis=2)
    if area.std() < 1:
        return 0.0
    return float(cv2.matchTemplate(area, shape, cv2.TM_CCOEFF_NORMED).max())


def state(screen: Screen, button: tuple[int, int]) -> str:
    x, y = button
    area = screen.image[y - RADIUS : y + RADIUS + 1, x - RADIUS : x + RADIUS + 1]
    down, right = np.mgrid[-RADIUS : RADIUS + 1, -RADIUS : RADIUS + 1]
    disc = area[down**2 + right**2 < RADIUS**2].reshape(-1, 1, 3)
    hue, saturation, _ = cv2.split(cv2.cvtColor(disc, cv2.COLOR_BGR2HSV))
    if ((hue < 18) & (saturation > 110)).mean() > 0.5:
        return ON
    return OFF if (disc.min(axis=2) > 200).mean() > 0.03 else LOCKED


def wanted(screen: Screen, skip: Container[tuple[int, int]] = ()) -> tuple[int, int] | None:
    """Der Knopf, der noch einzuschalten ist. None: Es steht schon richtig, oder die Knöpfe fehlen."""
    if not fighting(screen):
        return None
    for button in (X4, X2):
        now = state(screen, button)
        if now == ON:
            return None
        if now == OFF and button not in skip:
            return button
    return None


def auto_running(screen: Screen) -> bool:
    label = screen.find("Auto Battling", contains=True)
    return bool(label or (screen.find("Auto", region=RIGHT) and screen.find("Progress", region=RIGHT)))


def fighting(screen: Screen) -> bool:
    """Der Knopf "x2" ist nur während eines Kampfes zu sehen. Das kostet fast keine Rechenzeit."""
    return shape_score(screen) >= SHAPE_MATCH


def watch(bot: Bot, screen: Screen, pause: float) -> bool:
    """Ein Moment im laufenden Kampf: Geschwindigkeit prüfen und dann warten.

    Texte lesen ist das Teuerste am ganzen Bot. Solange "x2" zu sehen ist, geht der Kampf weiter, und der Bot
    schaut nur kurz auf das Bild. Spätestens nach WATCH_SECONDS liest er wieder alles, falls eine Meldung
    davor liegt. Fehlt der Knopf, wartet er wie bisher nur pause Sekunden. True: Es war ein Kampf zu sehen.
    """
    speed_up(bot, screen)
    bot.sleep(pause)
    end = bot.clock() + WATCH_SECONDS
    seen = False
    while bot.clock() < end and fighting(bot.glance()):
        seen = True
        bot.sleep(2)
    return seen


def speed_up(bot: Bot, screen: Screen) -> None:
    """Während eines Kampfes aufrufen. Klappt ein Knopf nicht, lässt der Bot ihn bis zum Ende des Laufs in Ruhe.

    Läuft Auto Battle, tippt er nichts an (Fynkenflug, 30.12.2026).
    """
    if auto_running(screen):
        return
    button = wanted(screen, bot.speed_failed)
    # Das Lesen dauert auf langsamen PCs Sekunden, der Kampf kann schon vorbei sein. Deshalb noch ein Blick.
    if button is None or wanted(bot.glance(), bot.speed_failed) != button:
        return
    name = "x4" if button == X4 else "x2"
    bot.tap(button, wait=1)
    if state(bot.glance(), button) == ON:
        log.info("Kampfgeschwindigkeit %s eingeschaltet.", name)
        return
    after = bot.look()
    answer = bot.handle_popup(after)
    if answer is PopupResult.NONE and state(after, button) == ON:
        return
    log.info("Kampfgeschwindigkeit %s lässt sich gerade nicht einschalten.", name)
    bot.speed_failed.add(button)
    bot.save_debug("geschwindigkeit", after)
