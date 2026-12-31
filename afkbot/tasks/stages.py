"""Stages pushen: eigene Aufstellung, dann empfohlene Aufstellungen."""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum, auto

import cv2
import numpy as np

from ..bot import CENTER, COPY_POPUPS, NETWORK_POPUPS, Bot, PopupResult
from ..errors import BotError
from ..guide import teams
from ..guide.modes import STAGES
from ..vision import LOWER, Line, Screen
from . import lineup, speed

log = logging.getLogger("afkbot")

NEXT_FORMATION = (989, 1030)
BATTLE = (850, 1780)
MAX_CARDS = 12  # Seiten von Lernkarten vor einem Kampf
BOTTOM_BAR = (0.0, 0.75, 1.0, 1.0)


# Leuchtende Karte neben dem Hamster: Belohnungen für geschaffte Stages. Ein Tipp holt alle auf einmal ab
# (Bilder vom 29. und 30.12.2026). Danach steht dort eine weiße Sprechblase wie "Reach 40 to Unlock".
REWARD_CARD = (780, 510)
CARD_AREA = (slice(465, 555), slice(690, 885))

MAX_TEAMS = 2  # MarmeladenSoos: je Stage nur das Hauptteam und ein zweites
TEAMS_LOST = "Hier geht es erst mit stärkeren Helden weiter"


@dataclass
class Progress:
    """Zählt mit, damit die Siege auch nach einem Fehler im Bericht stehen."""

    wins: int = 0
    lost: bool = False  # am Ende stand eine Niederlage


class Outcome(Enum):
    WON = auto()
    LOST = auto()
    STOP = auto()  # keine Versuche mehr oder letzte Stage erreicht


def ready(screen: Screen) -> bool:
    """Aufstellungsbildschirm vor einem Kampf. Neue Konten haben dort noch kein "Records"."""
    battle = screen.find("Battle", region=BOTTOM_BAR)
    return bool(battle and screen.find("Records", "Auto Battle", region=BOTTOM_BAR))


def _victory(screen: Screen) -> bool:
    """Siegbildschirm mit "Battle" für die nächste Stage.

    Den verzierten Schriftzug "VICTORY" liest die Texterkennung nicht zuverlässig,
    die Zeile über die gestiegenen AFK-Belohnungen schon.
    """
    signs = screen.find("AFK Rewards Increased", "AFK Reward", "Victory", contains=True)
    return bool(signs and screen.find("Battle", region=BOTTOM_BAR) and not ready(screen))


def _waitready(bot: Bot, timeout: float) -> bool:
    """Blättert vorher durch Lernkarten. Danach beginnt die Wartezeit neu, denn fünf Seiten dauern lange."""

    def card_or_ready(screen: Screen) -> str:
        return "Karte" if bot.turn_guide_card(screen) else "bereit" if ready(screen) else ""

    for _ in range(MAX_CARDS):
        if (found := bot.wait_until(card_or_ready, timeout)) != "Karte":
            return found is not None
    return False


def afk_stages(bot: Bot) -> None:
    """Kämpft mit dem besten Team und nach einer Niederlage noch mit einem zweiten."""
    end = bot.clock() + bot.config["kampf"]["max_minuten"] * 60
    total = 0
    lost_with: set[frozenset[str]] = set()
    try:
        while True:
            _open_afk_screen(bot)
            _enter(bot, (800, 1610))
            heroes = _best_team(bot, lost_with)
            if lost_with and not heroes:
                bot.note(TEAMS_LOST)  # es gibt kein zweites Team
                break
            done = Progress()
            try:
                _push(bot, "AFK Stages", done)
            finally:
                total += done.wins
            if done.wins:
                lost_with.clear()  # neue Stage, da dürfen beide wieder
                if heroes:
                    teams.save_best(bot.data_dir, heroes)
            if not done.lost or not heroes or bot.clock() >= end:
                break
            lost_with.add(heroes)
            if len(lost_with) >= MAX_TEAMS:
                bot.note(TEAMS_LOST)
                break
            log.info("Dieses Team kommt hier nicht weiter, probiere das zweite.")
            bot.goto_overview()
    finally:
        bot.note(f"{total} Stages geschafft")


def afk_stages_with_records(bot: Bot) -> None:
    """Letzter Versuch, wenn das eigene Team nicht reicht: Aufstellungen anderer Spieler für die Stage."""
    before = bot.config["kampf"]
    bot.config["kampf"] = before | {
        "auto_battle": False,
        "bei_niederlage_aufhoeren": False,
        "eigene_aufstellung_zuerst": False,
        "aufstellungen": max(before["aufstellungen"], 1),
        "versuche": 1,
    }
    try:
        _open_afk_screen(bot)
        _enter(bot, (800, 1610))
        push(bot, "AFK Stages")
    finally:
        bot.config["kampf"] = before


def _best_team(bot: Bot, skip: Iterable[frozenset[str]] = ()) -> frozenset[str]:
    return lineup.prepare(bot, STAGES, skip) if _waitready(bot, timeout=25) else frozenset()


def open_afk_formation(bot: Bot) -> None:
    """Öffnet nur die Aufstellung der nächsten AFK Stage, ohne zu kämpfen."""
    _open_afk_screen(bot)
    _enter(bot, (800, 1610))
    if not _waitready(bot, timeout=25):
        raise BotError("Die Aufstellung hat sich nicht geöffnet.")


def set_up_team(bot: Bot) -> None:
    """Stellt das beste Team in den AFK Stages auf und kämpft einmal, erst dann speichert es das Spiel."""
    open_afk_formation(bot)
    try:
        lineup.arrange(bot, STAGES)
        outcome = _fight(bot)
        result = {Outcome.WON: "gewonnen", Outcome.LOST: "verloren"}.get(outcome, "beendet")
        bot.note(f"Einmal mit dem besten Team gekämpft: {result}")
        if _waitready(bot, timeout=15):
            saved = lineup.is_best(bot, STAGES)
            bot.note("Das Spiel hat das Team gespeichert" if saved else "Das Team wurde nicht gespeichert")
    finally:
        bot.goto_overview()


def season_stages(bot: Bot) -> None:
    _open_afk_screen(bot)
    _enter(bot, (300, 1610))
    _best_team(bot)
    push(bot, "Saison-Stages")


def union_campaign(bot: Bot) -> None:
    bot.open_battle_mode("Campaign", "Union Campaign", tab="Guild")
    if button := bot.wait_for("Battle", region=LOWER):
        bot.tap(button, wait=3)
    push(bot, "Union Campaign")


def _open_afk_screen(bot: Bot) -> None:
    bot.open_battle_mode("AFK Stages", "AFK Stage")
    bot.need("Resonating Hall", region=(0.2, 0.88, 0.8, 1))
    bot.tap_point((550, 1080), "Resonating Hall", wait=2)  # evtl. Belohnungsfenster schließen
    claim_card(bot)


def card_glows(screen: Screen) -> bool:
    """Die Karte ist kräftig gelb und orange, die Sprechblase weiß, sonst ist es dort dunkel."""
    hue, saturation, value = cv2.split(cv2.cvtColor(screen.image[CARD_AREA], cv2.COLOR_BGR2HSV))
    return bool(((hue < 32) & (saturation > 150) & (value > 200)).mean() > 0.4)


def claim_card(bot: Bot) -> bool:
    """Holt die Belohnungen für geschaffte AFK Stages ab. Die Seite der AFK Stages muss offen sein."""
    if not card_glows(bot.glance()):
        return False
    if not bot.tap_point(REWARD_CARD, "Resonating Hall", wait=2):
        return False
    window = bot.wait_until(lambda s: s.find("claimed rewards from", "Rewards Obtained", contains=True), 6)
    if window is None:
        bot.save_debug("stage_belohnung")
        bot.handle_popup()
        return False
    # "Tap to close" erscheint erst nach einem Moment.
    if not bot.close_reward(timeout=8):
        bot.back()
    bot.note("Belohnungen für geschaffte AFK Stages abgeholt")
    return True


def _enter(bot: Bot, button: tuple[int, int]) -> None:
    if not bot.tap_point(button, "Resonating Hall", wait=3):
        raise BotError("Der Stage-Bildschirm sieht anders aus als erwartet.")
    bot.handle_popup()


def _auto_button(screen: Screen) -> Line | None:
    """Der Knopf "Auto Battle", aber nur wenn er freigeschaltet ist: dann ist er hell, sonst grau."""
    hit = screen.find("Auto Battle", region=BOTTOM_BAR)
    if hit is None:
        return None
    patch = screen.image[hit.y - 55 : hit.y - 35, hit.x - 80 : hit.x + 80]
    return hit if patch.size and np.median(patch.min(axis=2)) > 215 else None


def _battle_timer(screen: Screen) -> bool:
    """Während eines Kampfes läuft oben rechts die Zeit, zum Beispiel "67s"."""
    return any(ln.x > 900 and ln.y < 150 and re.fullmatch(r"\d{1,2}\s*s", ln.text) for ln in screen.lines)


def _stage_number(screen: Screen) -> int | None:
    for line in screen.lines:
        if line.y < 150 and (m := re.search(r"(?:Stage|Floor)\s*(\d+)", line.text)):
            return int(m[1])
    return None


def _auto_end(bot: Bot, screen: Screen) -> int | None:
    """Schließt das Ende von Auto Battle, eine Niederlage. Gibt die gemeldeten Siege zurück, sonst None.

    Am Ende steht "Auto Battle Complete" und "Cleared stage x12" (Legend Trial, 26.12.2026).
    """
    if screen.find("Auto Battle Complete", contains=True) is None:
        return 0 if _lost(bot, screen) else None
    found = [m for ln in screen.lines if (m := re.search(r"Cleared\D*(\d+)", ln.text))]
    cleared = int(found[0][1]) if found else 0
    log.info("Auto Battle ist fertig: %d geschafft.", cleared)
    bot.tap(screen.find("Tap to close", contains=True) or CENTER, wait=3)
    _lost(bot, bot.look())  # dahinter wartet die Niederlage, die Auto Battle beendet hat
    return cleared


# So lange darf bei Auto Battle kein Kampf zu sehen sein. Beim Zuschauen in speed.watch zählt "x2" als Kampf:
# Gelesen wird meist erst, wenn der Knopf weg ist, also auf dem Bild nach einem Sieg. Am 31.12.2026 hielt der
# Bot das für ein hängendes Spiel und brach den Turm auf Stockwerk 37 ab.
FROZEN_SECONDS = 180
MAX_JUMP = 15  # kurze Kämpfe verpasst er beim Lesen, so viele Stages dürfen dazwischen liegen


def _unknown_end(bot: Bot, screen: Screen, wins: int) -> tuple[int, Outcome]:
    """Auto Battle ist vorbei, aber ohne die übliche Meldung."""
    bot.save_debug("auto_battle_ende", screen)
    if _won(bot, screen):  # von Hand abgeschaltet, der letzte Kampf ging noch gut aus
        return wins + 1, Outcome.WON
    _leave_defeat(bot)
    return wins, Outcome.LOST


def _last_fight(bot: Bot, screen: Screen, seen: float) -> float:
    """Schaut eine Weile zu. Gibt zurück, wann zuletzt wirklich gekämpft wurde.

    "Auto Battling..." allein beweist das nicht, dafür muss die Uhr oder "x2" zu sehen sein.
    """
    fight = _battle_timer(screen) or speed.fighting(screen)
    return bot.clock() if speed.watch(bot, screen, 5) or fight else seen


def _frozen(bot: Bot, screen: Screen, seen: float) -> bool:
    """Hängt das Spiel? seen: Da lief zuletzt wirklich ein Kampf."""
    if bot.clock() - seen <= FROZEN_SECONDS:
        return False
    bot.save_debug("auto_battle_haengt", screen)
    bot.note("Das Spiel hing bei Auto Battle fest")
    return True


def _auto_battle(bot: Bot, button: Line, end: float, goal: int | None = None) -> tuple[int, Outcome]:
    """Lässt das Spiel selbst kämpfen und schaut nur zu. Gibt Siege und Ausgang zurück."""
    first = last = _stage_number(bot.look())
    log.info("Starte Auto Battle%s.", f" ab Stage {first}" if first else "")
    bot.tap(button, wait=4)
    ended = 0
    seen = bot.clock()  # zuletzt lief wirklich ein Kampf

    def wins() -> int:
        return last - first if first and last else 0

    while bot.clock() < end:
        screen = bot.look()
        if bot.handle_popup(screen, NETWORK_POPUPS) is not PopupResult.NONE:
            continue
        # Verlesene Nummern wie 431 statt 43 überspringen, es geht immer nur ein Stück weiter.
        number = _stage_number(screen)
        if number and (last is None or last < number <= last + MAX_JUMP):
            first, last = first or number, number
            log.info("Auto Battle: Stage %d", number)
            seen = bot.clock()
            if goal is not None and wins() >= goal:
                log.info("Ziel erreicht.")
                end_battle(bot)
                return wins(), Outcome.STOP
        if in_battle(screen):
            ended = 0
            seen = _last_fight(bot, screen, seen)
            if _frozen(bot, screen, seen):
                return wins(), Outcome.STOP  # goto_overview startet das Spiel danach neu
            continue
        if (cleared := _auto_end(bot, screen)) is not None:
            return max(cleared, wins()), Outcome.LOST
        # Zwischen zwei Stages kann kurz etwas anderes zu sehen sein, deshalb mehrmals hinschauen.
        ended += 1
        if ended >= 4:
            return _unknown_end(bot, screen, wins())
        bot.sleep(2)
    end_battle(bot)  # sonst hängt der Rückweg am laufenden Kampf
    return wins(), Outcome.STOP


def in_battle(screen: Screen) -> bool:
    return speed.auto_running(screen) or _battle_timer(screen)


def end_battle(bot: Bot) -> None:
    """Schaltet Auto Battle ab und wartet, bis der laufende Kampf vorbei ist."""
    _stop_auto(bot)
    bot.wait_until(lambda s: not in_battle(s), timeout=120)


def _stop_auto(bot: Bot) -> None:
    """Schaltet Auto Battle ab. Ein Tipp öffnet die Rückfrage dazu."""
    log.info("Schalte Auto Battle ab.")
    for _ in range(3):
        if not speed.auto_running(bot.look()):
            return
        bot.tap(CENTER)
        popup = bot.look().popup()
        if popup and "auto battle" in popup.text.lower():
            bot.tap(popup.confirm, wait=3)
            return


def push(bot: Bot, name: str, goal: int | None = None) -> int:
    """Kämpft sich durch die Stages und gibt die Zahl der Siege zurück. goal: nach so vielen ist Schluss."""
    done = Progress()
    try:
        _push(bot, name, done, goal)
    finally:
        bot.note(f"{done.wins} Stages geschafft")
    return done.wins


def _push(bot: Bot, name: str, done: Progress, goal: int | None = None) -> None:
    cfg = bot.config["kampf"]
    most = cfg["max_siege"] if goal is None else min(goal, cfg["max_siege"])
    end = bot.clock() + cfg["max_minuten"] * 60
    auto = cfg["auto_battle"]
    while done.wins < most and bot.clock() < end:
        if not _waitready(bot, timeout=25):
            if done.wins:
                break  # nach dem letzten Sieg kommt keine weitere Stage
            raise BotError(f"{name}: Der Kampfbildschirm wurde nicht gefunden. Schon alles geschafft?")
        button = _auto_button(bot.look()) if auto else None
        if button:
            more, outcome = _auto_battle(bot, button, end, None if goal is None else most - done.wins)
            done.wins += more
            done.lost = outcome is Outcome.LOST
            if outcome is Outcome.STOP or (done.lost and cfg["bei_niederlage_aufhoeren"]):
                break
            auto = outcome is Outcome.WON  # nach einer Niederlage weiter mit den Aufstellungen
            continue
        outcome = _beat_stage(bot, end)
        done.lost = outcome is Outcome.LOST
        if outcome is not Outcome.WON:
            break
        done.wins += 1
        log.info("%s: %d geschafft.", name, done.wins)


def _beat_stage(bot: Bot, end: float) -> Outcome:
    """Probiert Aufstellungen durch, bis die Stage gewonnen ist."""
    cfg = bot.config["kampf"]
    first = 0 if cfg["eigene_aufstellung_zuerst"] or cfg["aufstellungen"] == 0 else 1
    for number in range(first, cfg["aufstellungen"] + 1):
        if number > 0:
            copied = _copy_formation(bot, number)
            if copied is None:
                break
            if not copied:
                continue
        for attempt in range(1, cfg["versuche"] + 1):
            if bot.clock() >= end:
                return Outcome.STOP
            source = f"Aufstellung {number}" if number else "eigene Aufstellung"
            log.info("Kampf mit %s, Versuch %d", source, attempt)
            outcome = _fight(bot)
            if outcome is not Outcome.LOST:
                return outcome
            if cfg["bei_niederlage_aufhoeren"]:
                bot.note("Niederlage, höre wie eingestellt auf")
                return Outcome.LOST
            if not _waitready(bot, timeout=25):
                raise BotError("Nach der Niederlage ging es nicht zurück zur Aufstellung.")
    log.info("Alle Aufstellungen probiert, hier geht es gerade nicht weiter.")
    return Outcome.LOST


def _copy_formation(bot: Bot, number: int) -> bool | None:
    """Kopiert eine Aufstellung. False: nicht nutzbar, None: keine weiteren vorhanden."""
    records = bot.wait_for("Records", region=BOTTOM_BAR, timeout=3)
    if records is None:
        log.info("Empfohlene Aufstellungen sind noch nicht freigeschaltet.")
        return None
    bot.tap(records, wait=3)
    if not bot.wait_for("Copy", region=LOWER, timeout=8):
        log.info("Keine empfohlenen Aufstellungen vorhanden.")
        _leave_records(bot)
        return None
    for _ in range(number - 1):
        if not bot.tap_point(NEXT_FORMATION, "Copy"):
            break
    screen = bot.look()
    if screen.find("Manual Battle", contains=True):
        log.info("Aufstellung %d braucht Handsteuerung, überspringe.", number)
        _leave_records(bot)
        return False
    copy = screen.find("Copy", region=LOWER)
    if copy is None:
        _leave_records(bot)
        return None
    bot.tap(copy, wait=2)
    screen = bot.look()
    if cancel := screen.find("Cancel", region=LOWER):
        log.info("Für Aufstellung %d fehlen Helden oder Artefakte, überspringe.", number)
        bot.tap(cancel)
        _leave_records(bot)
        return False
    if bot.handle_popup(screen, COPY_POPUPS) in (PopupResult.COSTS, PopupResult.DECLINED):
        _leave_records(bot)
        return False
    if not _waitready(bot, timeout=10):
        _leave_records(bot)
        return False
    return True


def _leave_records(bot: Bot) -> None:
    for _ in range(3):
        screen = bot.look()
        if ready(screen):
            return
        if close := screen.find("Tap to close", contains=True):
            bot.tap(close)
        else:
            bot.back()
    if not _waitready(bot, timeout=5):
        raise BotError("Die Aufstellungsliste ließ sich nicht schließen.")


def _start(bot: Bot) -> bool:
    for _ in range(8):
        screen = bot.look()
        result = bot.handle_popup(screen)
        if result is PopupResult.COSTS:
            bot.note("Weitere Kämpfe würden etwas kosten")
            return False
        if result is PopupResult.DECLINED:
            raise BotError("Vor dem Kampf kam ein unbekanntes Popup, Bild siehe Ordner debug.")
        if result in (PopupResult.CONFIRMED, PopupResult.CLOSED):
            continue
        if not ready(screen):
            return True
        bot.tap(screen.find("Battle", region=BOTTOM_BAR) or BATTLE, wait=3)
    raise BotError("Der Kampf startet nicht. Sind Helden aufgestellt?")


def is_defeat(screen: Screen) -> bool:
    return bool(screen.find("Retry", "Power Up", region=LOWER) or screen.find("Defeat"))


def _lost(bot: Bot, screen: Screen) -> bool:
    """Erkennt eine Niederlage und verlässt den Bildschirm, außer der Bot soll danach aufhören."""
    if not is_defeat(screen):
        return False
    _leave_defeat(bot, screen.find("Retry", region=LOWER))
    return True


def _leave_defeat(bot: Bot, retry: Line | None = None) -> None:
    if bot.config["kampf"]["bei_niederlage_aufhoeren"]:
        return  # nichts antippen, "Retry" könnte sofort neu kämpfen
    if retry:
        bot.tap(retry, wait=3)
    else:
        bot.back(wait=3)


def _won(bot: Bot, screen: Screen) -> bool:
    """Erkennt einen Sieg und geht zur nächsten Stage."""
    if _victory(screen):
        bot.tap(screen.find("Battle", region=BOTTOM_BAR), wait=3)
    elif hit := screen.find("Next", "Continue", region=LOWER):
        bot.tap(hit, wait=3)
    elif screen.find("Victory Rewards", contains=True):
        bot.tap_point((550, 1800), "Victory Rewards", wait=3)
    else:
        return False
    return True


def _fight(bot: Bot) -> Outcome:
    if not _start(bot):
        return Outcome.STOP
    end = bot.clock() + 300
    unknown = 0
    while bot.clock() < end:
        screen = bot.look()
        if bot.handle_popup(screen, NETWORK_POPUPS) is not PopupResult.NONE:
            continue
        # Niederlage zuerst prüfen: dort kann zusätzlich "Next" o. Ä. stehen.
        if _lost(bot, screen):
            return Outcome.LOST
        if _won(bot, screen):
            return Outcome.WON
        if screen.find("Tap to close", region=LOWER, contains=True):
            log.info("Letzte Stage erreicht.")
            return Outcome.STOP
        # "Battle" ohne Zeichen für einen Sieg: vermutlich eine Niederlage, deren Schriftzug nicht lesbar war.
        unknown = unknown + 1 if screen.find("Battle", region=BOTTOM_BAR) and not ready(screen) else 0
        if unknown >= 3:
            log.warning("Unbekanntes Kampfende, werte es als Niederlage.")
            bot.save_debug("kampfende", screen)
            _leave_defeat(bot)
            return Outcome.LOST
        speed.watch(bot, screen, 2)
    raise BotError("Der Kampf war nach 5 Minuten nicht vorbei.")
