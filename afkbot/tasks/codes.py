"""Löst Promo-Codes im Spiel ein (Plan 28, Wunsch von Fynkenflug).

Der Weg: eigenes Profil, "Settings", Reiter "Others", "Redeem Code" (Bilder vom 30.12.2026). Der Bot meldet
sich nirgends an und gibt keine Spieler-ID ein. Jeden Code versucht er nur einmal, das Ergebnis steht in
codes.json. Bei abgelaufenen steht dort "This redeem code has expired.", die Meldung für benutzte haben wir noch
nicht gesehen. Versteht er eine nicht, speichert er ein Bild und hört für den Tag auf.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import date
from pathlib import Path

from ..bot import Bot
from ..errors import BotError
from ..guide import promo
from ..guide.web import GuideError
from ..vision import Screen
from .graphics import open_settings

log = logging.getLogger("afkbot")

FILE = "codes.json"
MAX_PER_DAY = 5
QUESTION = "Please enter a redeem code"
FIELD = (0.0, 0.47, 0.85, 0.52)
KEYBOARD_LINE = (0.0, 0.95, 1.0, 1.0)  # das Eingabefeld von Android ganz unten, daneben "OK"
REDEEMED, UNCLEAR = "eingelöst", "unklar"
# Die erste ist aus dem Spiel, die anderen sind vermutet
ANSWERS = (
    ("abgelaufen", re.compile(r"expired", re.I)),
    ("schon benutzt", re.compile(r"already|redeemed|been used|claimed", re.I)),
    ("ungültig", re.compile(r"invalid|incorrect|not exist|not found|wrong", re.I)),
)
SHOTS = 4  # Meldungen verschwinden schnell, das Lesen dauert. Deshalb erst Bilder machen, dann lesen.


def run(bot: Bot) -> None:
    known = _load(bot.data_dir)
    today = date.today().isoformat()
    tried = [c for c in known.values() if c["tag"] == today]
    if any(c["ergebnis"] == UNCLEAR for c in tried):
        bot.note("Heute kam schon eine unklare Meldung, morgen geht es mit den Codes weiter")
        return
    todo = [c for c in _candidates(bot) if c.upper() not in known][: max(0, MAX_PER_DAY - len(tried))]
    if not todo:
        bot.note("Keine neuen Promo-Codes")
        return
    open_settings(bot, "Others")
    for code in todo:
        _enter(bot, code)
        # Vor dem Bestätigen merken: Bricht danach etwas ab, versucht er denselben Code nicht noch einmal.
        known[code.upper()] = {"code": code, "tag": today, "ergebnis": UNCLEAR}
        _save(bot.data_dir, known)
        result = _confirm(bot)
        known[code.upper()]["ergebnis"] = result
        _save(bot.data_dir, known)
        bot.note(f"Promo-Code {code}: {result}")
        if result == UNCLEAR:
            break
    bot.goto_overview()


def _candidates(bot: Bot) -> list[str]:
    own = []
    for code in bot.config["codes"]["eigene"]:
        if promo.CODE.fullmatch(code.strip()):
            own.append(code.strip())
        else:
            bot.note(f"'{code}' in eigene-config.toml sieht nicht wie ein Promo-Code aus")
    found = []
    if bot.config["codes"]["suchen"]:
        try:
            found = promo.find()
        except GuideError as error:
            bot.note(str(error))
    return list({c.upper(): c for c in reversed([*own, *found])}.values())[::-1]


def _same(text: str, code: str) -> bool:
    """O und 0 sowie I, l und 1 verwechselt die Texterkennung."""

    def plain(value: str) -> str:
        return re.sub(r"[^A-Z0-9]", "", value.upper()).translate(str.maketrans("OIL", "011"))

    return plain(text) == plain(code)


def _enter(bot: Bot, code: str) -> None:
    """Schreibt den Code ins Feld und prüft, ob er dort richtig steht. Bestätigt ist er damit noch nicht."""
    if not bot.tap_text("Redeem Code", wait=2.5):
        raise BotError("'Redeem Code' fehlt in den Einstellungen")
    field = bot.wait_for("Tap to enter", region=FIELD)
    if field is None:
        raise BotError("Das Feld für Promo-Codes ist nicht offen oder nicht leer")
    # Das Eingabefeld von Android kann schon offen sein. Sein "OK" zeigt das.
    if not bot.look().find("OK", region=KEYBOARD_LINE):
        bot.tap(field, wait=2)
    bot.device.type_text(code)
    bot.sleep(1)
    if ok := bot.look().find("OK", region=KEYBOARD_LINE):
        bot.tap(ok, wait=1.5)
    screen = bot.look()
    typed = any(_same(ln.text, code) for ln in screen.lines if 900 < ln.y < 1000)
    if not (screen.popup() and typed and screen.find(QUESTION, contains=True)):
        bot.save_debug("code_eingabe", screen)
        raise BotError(f"Der Code {code} steht nicht richtig im Feld")


def _confirm(bot: Bot) -> str:
    before = bot.look()
    popup = before.popup()
    if popup is None or before.find(QUESTION, contains=True) is None:
        raise BotError("Das Feld für Promo-Codes ist nicht mehr offen")
    bot.tap(popup.confirm, wait=0.7)
    images = []
    for _ in range(SHOTS):
        images.append(bot.glance().image)
        bot.sleep(0.6)
    old = {ln.key for ln in before.lines}
    result, shown = UNCLEAR, None
    for image in images:
        screen = Screen(image, bot.reader(image))
        if screen.find("Rewards Obtained", contains=True):
            result = REDEEMED
            break
        text = " ".join(ln.text for ln in screen.lines if ln.key not in old)
        if hit := next((name for name, words in ANSWERS if words.search(text)), None):
            result, shown = hit, screen
            break
    if result == REDEEMED:
        if not bot.close_reward(timeout=8):
            bot.back()
    else:
        # Auch verstandene Meldungen aufheben, bis wir ihren Wortlaut kennen.
        bot.save_debug("code_meldung", shown or Screen(images[0], bot.reader(images[0])))
    _close(bot)
    return result


def _close(bot: Bot) -> None:
    """Schließt das Feld, bis wieder "Redeem Code" in den Einstellungen zu sehen ist."""
    for _ in range(3):
        screen = bot.look()
        if screen.find("Redeem Code") and not screen.find(QUESTION, contains=True):
            return
        popup = screen.popup()
        if popup and popup.cancel:
            bot.tap(popup.cancel)
        else:
            bot.back()


def _load(folder: Path) -> dict[str, dict]:
    try:
        data = json.loads((folder / FILE).read_text(encoding="utf-8"))
        return {k: {"code": v["code"], "tag": v["tag"], "ergebnis": v["ergebnis"]} for k, v in data.items()}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise BotError(f"{FILE} ist nicht lesbar. Bitte die Datei löschen.") from error


def _save(folder: Path, known: dict[str, dict]) -> None:
    text = json.dumps(known, ensure_ascii=False, indent=1)
    (folder / FILE).write_text(text, encoding="utf-8")
