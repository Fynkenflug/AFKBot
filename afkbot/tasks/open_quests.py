"""Offene Tagesquests lesen und dafür die passenden Aufgaben des Bots starten.

Der Bot tippt nie auf "Go", denn das führt an Stellen, die er nicht kennt. Er
startet nur Aufgaben, die in den Einstellungen erlaubt sind, und keine, die in
diesem Lauf schon dran war. Unbekannte Quests meldet er mit ihrem Text.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from ..bot import Bot, PopupResult
from ..errors import BotError, NotAvailable
from ..vision import Line, Screen
from .dailies import quests as claim_quests

log = logging.getLogger("afkbot")

# Stichwörter im Quest-Text -> Aufgabe. Die erste passende Zeile gilt, Genaueres steht also oben.
# Aus dem echten Spiel: AFK Challenge, Instant AFK Rewards, Purchase from Emporium,
# Give Favor, Claim Favor.
# Die übrigen Texte sind Annahmen, bis sie jemand im echten Spiel abgelesen hat.
RULES = (
    # Kaufen und Beschwören immer zuerst: Dafür startet der Bot nie etwas.
    (r"summon|recruit|purchase|\bbuy\b|\bspend|diamond|emporium|\bstore\b", None),
    (r"(give|claim) favor", None),  # Geben verbraucht Geschenke, Abholen kennt der Bot noch nicht
    (r"dream realm", "dream_realm"),
    (r"supreme arena|honor duel|arcane labyrinth|legend trial", None),
    (r"\barena\b", "arena"),
    (r"friend", "freunde"),
    (r"\bmail\b", "post"),
    (r"level up|hero level|upgrade.*hero", "leveln"),
    (r"afk stage|afk challenge", "stages"),
    (r"afk reward|afk progress|instant afk", "belohnungen"),
    (r"guild", "gilde"),
)
TITLE_ABOVE = (40, 180)  # so weit steht der Text über dem Knopf, im Spiel sind es 127
MAX_PAGES = 4


@dataclass(frozen=True)
class Quest:
    text: str
    task: str | None  # None: dafür gibt es keine Aufgabe
    known: bool = True


def classify(text: str) -> Quest:
    for pattern, task in RULES:
        if re.search(pattern, text, re.I):
            return Quest(text, task)
    return Quest(text, None, known=False)


def _is_title(line: Line) -> bool:
    return line.x < 760 and len(re.findall(r"[A-Za-z]", line.text)) >= 4


def open_quests(screen: Screen) -> list[Quest]:
    """Alle Quests mit einem Knopf "Go". Der Text steht links über dem Knopf."""
    buttons = sorted(screen.find_all("Go", region=(0.6, 0.1, 1, 0.95)), key=lambda ln: ln.y)
    low, high = TITLE_ABOVE
    quests = []
    for button in buttons:
        lines = [ln for ln in screen.lines if _is_title(ln) and low < button.y - ln.y < high]
        if text := " ".join(ln.text for ln in sorted(lines, key=lambda ln: (ln.y // 20, ln.x))):
            quests.append(classify(text))
    return quests


def read_all(bot: Bot) -> list[Quest]:
    """Liest die ganze Liste und scrollt, bis nichts Neues mehr kommt."""
    bot.open_menu("Quests")
    if not bot.wait_for("Daily Quests", contains=True, timeout=8):
        raise BotError("Die Liste der Tagesquests hat sich nicht geöffnet.")
    found: dict[str, Quest] = {}
    for _ in range(MAX_PAGES):
        screen = bot.look()
        if bot.handle_popup(screen) is not PopupResult.NONE:
            continue
        new = [q for q in open_quests(screen) if q.text not in found]
        if not new:
            break
        found |= {q.text: q for q in new}
        bot.device.swipe(540, 1300, 540, 800, 1200)
        bot.sleep(2)
    return list(found.values())


def run(bot: Bot) -> None:
    allowed = bot.config["tagesquests"]["erlaubt"]
    quests = read_all(bot)
    log.info("%d offene Tagesquests.", len(quests))
    started: set[str] = set()
    for quest in quests:
        if not quest.known:
            bot.note(f"Unbekannte Quest: {quest.text}")
        elif quest.task is None:
            bot.note(f"Bitte selbst erledigen: {quest.text}")
        elif quest.task not in allowed:
            bot.note(f"Nicht erlaubt ({quest.task}): {quest.text}")
        elif quest.task in bot.done:
            log.info("%s war in diesem Lauf schon dran: %s", quest.task, quest.text)
        elif quest.task not in started:
            started.add(quest.task)
            _start(bot, quest)
    claim_quests(bot)
    bot.note(f"{len(quests)} offene Quests gelesen, {len(started)} Aufgaben gestartet")


def _start(bot: Bot, quest: Quest) -> None:
    """Startet eine Aufgabe. Klappt sie nicht, geht es mit der nächsten Quest weiter."""
    from . import TASKS  # erst hier, weil diese Aufgabe selbst in der Liste steht

    log.info("Quest %r: starte %s", quest.text, quest.task)
    try:
        TASKS[quest.task][1](bot)
    except NotAvailable as problem:
        bot.note(f"{quest.task} übersprungen: {problem}")
    except BotError as problem:
        bot.save_debug(f"quest_{quest.task}")
        bot.note(f"{quest.task} fehlgeschlagen: {problem}")
    else:
        bot.done.add(quest.task)
