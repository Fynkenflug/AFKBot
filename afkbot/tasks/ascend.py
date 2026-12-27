"""Nächsten Aufstieg laut Guide im Spiel ansehen (preview) oder ausführen (run).

Der Knopf "Ascend" auf dem Heldenbildschirm öffnet nur das Aufstiegsfenster.
preview tippt in diesem Fenster nichts an, liest es und geht zurück.

run bestätigt genau einen Aufstieg am Tag, ist aber fest gesperrt, siehe APPROVED. Ein Aufstieg
lässt sich nicht zurücknehmen, deshalb bricht run bei jeder Unklarheit ab.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import cv2

from .. import guide
from ..bot import Bot, PopupResult
from ..errors import BotError, NotAvailable
from ..guide import advisor, store
from ..invest import Step
from ..vision import Line, Screen
from .heroes import HALL_LABELS, first_hero, open_hall
from .roster import END_MARKERS, MAX_HEROES, MAX_UNKNOWN, NEXT_HERO, match_rank, read_hero

log = logging.getLogger("afkbot")

BUTTON_AREA = (0.05, 0.9, 0.7, 1.0)

# Freigabe von Fynkenflug. Nur er entscheidet das, siehe CLAUDE.md und Aufgabe 16 in AUSTAUSCH.md.
APPROVED = False
TIERS = "SA"  # nur Helden weit oben in der Rangliste
LOG_FILE = "aufstiege.json"
# Aufstiegsfenster im echten Spiel (23.12.2026): "Elite+" (354, 1306), "Epic" (720, 1312),
# "Ascend" (626, 1771), darunter vorhandene und nötige Kopien "1/3" (656, 1828)
RANK_ROW = (1230, 1390)
CONFIRM_AREA = (0.4, 0.9, 0.75, 0.94)
AMOUNT = re.compile(r"(\d+)\s*/\s*(\d+)")


def preview(bot: Bot) -> None:
    state, names = _load(bot)
    if (step := _step(bot, state)) is None:
        return
    _open_hero(bot, names, step)
    _look_at_panel(bot, step)


def run(bot: Bot) -> None:
    if reasons := locks(bot):
        raise NotAvailable("Automatische Aufstiege sind gesperrt: " + "; ".join(reasons))
    state, names = _load(bot)
    if (step := _step(bot, state)) is None:
        return
    tier = state.guide["helden"].get(step.hero.name)
    if tier not in tuple(TIERS):
        bot.note(f"{step.hero.name} steht nur auf Stufe {tier}, der Bot steigt nur bei {TIERS} selbst auf")
        return
    _open_hero(bot, names, step)
    try:
        _confirm(bot, names, step)
    finally:
        bot.goto_overview()


def locks(bot: Bot) -> list[str]:
    """Gründe, warum der Bot gerade nicht selbst aufsteigen lassen darf."""
    reasons = []
    if not APPROVED:
        reasons.append("Fynkenflug hat sie noch nicht freigegeben")
    if not bot.config["aufstieg"]["automatisch"]:
        reasons.append("automatisch = false unter [aufstieg]")
    trust = advisor.trust(bot.data_dir)
    if not trust.enough:
        reasons.append(trust.text)
    try:
        last = _last(bot.data_dir)
    except (OSError, ValueError, KeyError, TypeError):
        return [*reasons, f"{LOG_FILE} ist nicht lesbar"]
    if last and not last["bestaetigt"]:
        reasons.append(
            f"der letzte Aufstieg ({last['held']}) ist ungeklärt, bitte prüfen und {LOG_FILE} löschen"
        )
    elif last and last["tag"] == _today():
        reasons.append("heute gab es schon einen")
    return reasons


def _today() -> str:
    return datetime.now().date().isoformat()


def _last(folder: Path) -> dict:
    path = folder / LOG_FILE
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {name: data[name] for name in ("tag", "held", "bestaetigt")}


def _remember(bot: Bot, step: Step, confirmed: bool) -> None:
    store.write_json(
        bot.data_dir / LOG_FILE,
        {
            "tag": _today(),
            "held": step.hero.name,
            "von": step.hero.ascension,
            "nach": step.next_tier,
            "bestaetigt": confirmed,
        },
    )


def objections(screen: Screen, step: Step) -> list[str]:
    """Was im Aufstiegsfenster nicht zum Vorschlag passt. Nur ohne Einwand darf bestätigt werden."""
    if not screen.find("Hero Ascension", "ero Ascension", contains=True):
        return ["das ist nicht das Aufstiegsfenster"]
    found = []
    rows = [ln for ln in screen.lines if RANK_ROW[0] < ln.y < RANK_ROW[1] and match_rank(ln.text)]
    if [match_rank(ln.text) for ln in sorted(rows, key=lambda ln: ln.x)] != [
        step.hero.ascension,
        step.next_tier,
    ]:
        found.append(f"dort steht nicht genau {step.hero.ascension} -> {step.next_tier}")
    if step.acorns or not step.copies:
        found.append("der Aufstieg kostet nicht nur Kopien, das kennt der Bot noch nicht")
    amounts = [m for ln in screen.lines if ln.y > 1400 and (m := AMOUNT.fullmatch(ln.text.strip()))]
    if len(amounts) != 1:
        found.append(f"{len(amounts)} Mengenangaben statt einer")
    else:
        have, need = int(amounts[0][1]), int(amounts[0][2])
        if need != step.copies:
            found.append(f"das Spiel verlangt {need} Kopien, der Guide rechnet mit {step.copies}")
        if have < need:
            found.append(f"erst {have} von {need} Kopien da")
    button = screen.find("Ascend", region=CONFIRM_AREA)
    if button is None:
        found.append("kein Knopf 'Ascend'")
    else:
        if Bot.price_near(screen, (button.x, button.y)):
            found.append("ein Preis steht in der Nähe")
        if not _coloured(screen, button):
            found.append("der Knopf ist grau")
    return found


def _coloured(screen: Screen, button: Line) -> bool:
    patch = screen.image[button.y - 30 : button.y + 30, button.x - 110 : button.x + 110]
    return bool(patch.size and (cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)[:, :, 1] > 70).mean() > 0.5)


def _confirm(bot: Bot, names: list[str], step: Step) -> None:
    """Bestätigt den Aufstieg und prüft danach am Helden, ob er geklappt hat."""
    screen = _open_panel(bot, step)
    bot.save_debug("aufstieg_vorher", screen)
    if against := objections(screen, step):
        bot.note(f"{step.hero.name} nicht aufgestiegen: {'; '.join(against)}")
        return
    bot.sleep(1)
    screen = bot.look()  # zweimal lesen, ein Lesefehler wäre hier teuer
    if screen.popup() or objections(screen, step):
        raise BotError("Das Aufstiegsfenster las sich beim zweiten Mal anders, nichts bestätigt.")
    # Vorher notieren: Bricht hier etwas ab, bleibt der Bot gesperrt, bis ein Mensch nachgesehen hat.
    _remember(bot, step, confirmed=False)
    bot.tap(screen.find("Ascend", region=CONFIRM_AREA), wait=4)
    bot.save_debug("aufstieg_nachher")
    # Eine unbekannte Rückfrage lehnt handle_popup ab. Ihren Text kennen wir noch nicht.
    if bot.handle_popup() is not PopupResult.NONE:
        raise BotError("Nach 'Ascend' kam eine Rückfrage, Bild siehe Ordner debug.")
    bot.close_reward()
    bot.goto_overview()
    after = replace(step, hero=replace(step.hero, ascension=step.next_tier))
    _open_hero(bot, names, after)
    _remember(bot, step, confirmed=True)
    bot.note(f"{step.hero.name} ist aufgestiegen: {step.hero.ascension} -> {step.next_tier}")


def _load(bot: Bot) -> tuple[guide.State, list[str]]:
    settings = bot.config["guide"]
    try:
        state = guide.load(bot.data_dir, settings["helden"], phase=settings["phase"])
        names = store.hero_names(bot.data_dir)
    except (guide.GuideError, ValueError) as error:
        raise BotError(f"Ohne aktuellen Guide kein Aufstieg: {error}") from error
    return state, names


def _step(bot: Bot, state: guide.State) -> Step | None:
    if state.advice.step is None:
        for doubt in state.advice.doubts:
            bot.note(f"Kein Vorschlag: {doubt}")
    return state.advice.step


def _open_hero(bot: Bot, names: list[str], step: Step) -> None:
    open_hall(bot)
    if not bot.tap_point(first_hero(bot.look()), *HALL_LABELS, wait=4):
        raise BotError("Die Resonating Hall sieht anders aus als erwartet.")
    _find(bot, names, step)


def _find(bot: Bot, names: list[str], step: Step) -> None:
    """Blättert zum Helden und prüft, ob sein Aufstieg noch zum Vorschlag passt."""
    seen: set[str] = set()
    unknown = repeated = 0
    for _ in range(MAX_HEROES):
        hero = read_hero(bot, bot.device.screenshot(), names)
        if hero is None:
            unknown += 1
            if unknown >= MAX_UNKNOWN:
                raise BotError("Drei Helden hintereinander nicht erkannt.")
        elif hero["name"] == step.hero.name:
            if hero["aufstieg"] != step.hero.ascension:
                raise BotError(
                    f"{step.hero.name}: Im Spiel steht {hero['aufstieg'] or 'nichts Lesbares'}, "
                    f"der Vorschlag geht von {step.hero.ascension} aus. Bitte neu scannen."
                )
            return
        else:
            unknown = 0
            repeated = repeated + 1 if hero["name"] in seen else 0
            seen.add(hero["name"])
            if hero["name"] in END_MARKERS or repeated >= 2:
                break
        bot.tap(NEXT_HERO, wait=1.5)
    raise BotError(f"{step.hero.name} wurde im Spiel nicht gefunden.")


def _open_panel(bot: Bot, step: Step) -> Screen:
    button = bot.wait_for("Ascend", region=BUTTON_AREA, timeout=5)
    if button is None:
        bot.save_debug("aufstieg_kein_knopf")
        raise NotAvailable(f"Bei {step.hero.name} gibt es gerade keinen Knopf 'Ascend'")
    bot.tap(button, wait=3)
    return bot.look()


def _look_at_panel(bot: Bot, step: Step) -> None:
    screen = _open_panel(bot, step)
    bot.save_debug("aufstieg_vorschau", screen)
    try:
        if bot.handle_popup(screen) is not PopupResult.NONE:
            raise BotError("Statt des Aufstiegsfensters kam ein Popup, Bild siehe Ordner debug.")
        bot.note(
            f"{step.hero.name}: {step.hero.ascension} -> {step.next_tier}, laut Guide {step.cost_text()}"
        )
        fits = step.next_tier in ranks(screen)
        bot.note("Das Fenster passt dazu" if fits else f"Im Fenster steht '{step.next_tier}' nicht lesbar")
        against = objections(screen, step)
        bot.note("Bestätigen würde er: " + (f"nein, {'; '.join(against)}" if against else "ja"))
        log.info("Texte im Fenster: %s", " | ".join(ln.text for ln in screen.lines))
    finally:
        bot.goto_overview()


def ranks(screen: Screen) -> set[str]:
    return {rank for line in screen.lines if (rank := match_rank(line.text))}
