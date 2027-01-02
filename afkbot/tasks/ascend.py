"""Nächsten Aufstieg laut Guide im Spiel ansehen (preview) oder ausführen (run).

Der Knopf "Ascend" auf dem Heldenbildschirm öffnet nur das Aufstiegsfenster.
preview tippt in diesem Fenster nichts an, liest es und geht zurück.

run lässt alle Helden aufsteigen, bei denen das nur eigene Kopien kostet, mit alle_mit_kopien = false nur die,
die der Guide empfiehlt. Er bestätigt nur, wenn im Fenster alles passt. Fynkenflug hat das am 28. und 30.12.2026
freigegeben. Ein Aufstieg lässt sich nicht zurücknehmen:
Ist danach unklar, ob er geklappt hat, sperrt sich run, bis ein Mensch nachgesehen hat.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from .. import guide
from ..bot import Bot, PopupResult
from ..errors import BotError, NotAvailable
from ..guide import store
from ..invest import ASCENSION_COST, ASCENSIONS, Hero, Step
from ..vision import Line, Screen
from . import portraits
from .heroes import HALL_LABELS, first_hero, new_item_marks, open_hall
from .roster import MAX_HEROES, MAX_UNKNOWN, NEXT_HERO, match_rank, read_hero

log = logging.getLogger("afkbot")

BUTTON_AREA = (0.05, 0.9, 0.7, 1.0)

TIERS = "SA"  # nur Helden weit oben in der Rangliste
LOG_FILE = "aufstiege.json"
# Aufstiegsfenster im echten Spiel (23.12.2026): "Elite+" (354, 1306), "Epic" (720, 1312),
# "Ascend" (626, 1771), darunter vorhandene und nötige Kopien "1/3" (656, 1828)
# Schaltet die Stufe etwas frei (Mythic+: exklusive Ausrüstung), steht die Zeile weiter oben (Bild vom 02.01.2027).
RANK_ROWS = ((1230, 1390), (920, 1010))
CONFIRM_AREA = (0.4, 0.9, 0.75, 0.94)
HERO_MARKS = (60, 720, 1080, 1600)  # Bereich der Heldenbilder in der Halle
MAX_MARKED, MAX_IN_A_ROW = 80, 6
AMOUNT = re.compile(r"(\d+)\s*/\s*(\d+)")


def preview(bot: Bot) -> None:
    state, names = _load(bot)
    if (step := _step(bot, state)) is None:
        return
    hero = _open_hero(bot, names, step.hero.name)
    if hero["aufstieg"] != step.hero.ascension:
        raise BotError(
            f"{step.hero.name}: Im Spiel steht {hero['aufstieg'] or 'nichts Lesbares'}, "
            f"der Vorschlag geht von {step.hero.ascension} aus. Bitte neu scannen."
        )
    _look_at_panel(bot, step)


def run(bot: Bot) -> None:
    if reason := lock(bot):
        raise NotAvailable(reason)
    if bot.config["aufstieg"]["alle_mit_kopien"]:
        _run_all(bot)
        return
    state, names = _load(bot)
    for doubt in state.advice.doubts:
        bot.note(f"Kein Aufstieg: {doubt}")
    tiers = state.guide["helden"]
    wanted = {s.hero.name: s for s in state.advice.steps if tiers.get(s.hero.name) in tuple(TIERS)}
    if not wanted:
        return
    done = 0
    try:
        _open_first(bot)
        for hero in _browse(bot, names):
            if hero and (step := wanted.pop(hero["name"], None)):
                done += _try(bot, names, step, hero)
            if not wanted:
                break
    finally:
        bot.note(f"{done} Aufstiege geschafft")
        bot.goto_overview()


def _run_all(bot: Bot) -> None:
    """Lässt jeden Helden aufsteigen, bei dem es nur eigene Kopien kostet (Fynkenflug, 30.12.2026).

    Kopien eines Helden taugen für nichts anderes. Eicheln teilen sich dagegen alle Helden, dafür bestätigt er nie.
    In der Halle öffnet er nur Helden mit einem Ausrufezeichen, das geht viel schneller als alle durchzublättern.
    """
    try:
        names = store.hero_names(bot.data_dir)
    except guide.GuideError as error:
        raise BotError(f"Ohne Heldenliste keine Aufstiege: {error}") from error
    done, tried, scrolled = 0, [], False
    open_hall(bot)
    try:
        for _ in range(MAX_MARKED):
            screen = bot.look()
            if not screen.find(*HALL_LABELS):
                open_hall(bot)
                scrolled = False
                continue
            hero = next((h for h in marked(screen, scrolled) if not portraits.known(h[1], tried)), None)
            if hero is None:
                bot.device.swipe(*portraits.HALL_SWIPE)
                bot.sleep(1.5)
                if not portraits.moved(screen, bot.look()):
                    break  # unten angekommen
                scrolled = True
                continue
            tried.append(hero[1])
            if portraits.open_hero(bot, hero[0]):
                done += _raise(bot, names)
                bot.back(wait=2)
    finally:
        bot.note(f"{done} Aufstiege geschafft")
        bot.goto_overview()


def marked(screen: Screen, scrolled: bool = False) -> list[tuple[tuple[int, int], np.ndarray]]:
    """Heldenbilder der Halle mit einem Ausrufezeichen rechts oben."""
    marks = new_item_marks(screen.image, HERO_MARKS)
    return [
        (place, crop)
        for place, crop in portraits.slots(screen, scrolled)
        if any(45 < x - place[0] < 100 and 75 < place[1] - y < 130 for x, y in marks)
    ]


def _raise(bot: Bot, names: list[str]) -> int:
    """Auf dem Heldenbildschirm: aufsteigen, solange die Kopien reichen."""
    done = 0
    for _ in range(MAX_IN_A_ROW):
        hero = read_hero(bot, bot.device.screenshot(), names)
        step = copies_step(bot.look(), hero) if hero else None
        if step is None or not _try(bot, names, step, hero):
            break
        done += 1
    return done


def copies_step(screen: Screen, hero: dict) -> Step | None:
    """Der nächste Aufstieg, wenn er nur Kopien kostet und genug da sind. Am Knopf steht zum Beispiel "1/1".

    Ob dort Kopien oder Eicheln stehen, verrät die Menge: Eicheln kosten 50, 100 oder 200, Kopien nie so viel.
    """
    button = screen.find("Ascend", region=BUTTON_AREA)
    if button is None or hero["aufstieg"] in (None, ASCENSIONS[-1]):
        return None
    near = [ln for ln in screen.lines if abs(ln.x - button.x) < 160 and abs(ln.y - button.y) < 90]
    amounts = [m for ln in near if (m := AMOUNT.fullmatch(ln.text.strip()))]
    if len(amounts) != 1 or int(amounts[0][1]) < int(amounts[0][2]):
        return None
    need, tier = int(amounts[0][2]), ASCENSIONS[ASCENSIONS.index(hero["aufstieg"]) + 1]
    costs = [group[tier] for group in ASCENSION_COST.values() if tier in group]
    if (need, 0) not in costs or need in {acorns for _, acorns in costs}:
        log.info("%s: %d für %s sind keine Kopien, lasse es.", hero["name"], need, tier)
        return None
    return Step(Hero(hero["name"], hero["aufstieg"], hero["ex"]), tier, tier, need, 0, "")


def _try(bot: Bot, names: list[str], step: Step, hero: dict) -> bool:
    """Ein Held auf seinem Heldenbildschirm. Danach steht der Bot wieder dort."""
    if hero["aufstieg"] != step.hero.ascension:
        log.info("%s: im Spiel %s, im Scan %s.", hero["name"], hero["aufstieg"], step.hero.ascension)
        return False
    button = bot.wait_for("Ascend", region=BUTTON_AREA, timeout=3)
    if button is None or _too_few(bot.look(), button):
        return False
    confirmed = _confirm(bot, step)
    if not confirmed:
        bot.back(wait=2)
    now = read_hero(bot, bot.device.screenshot(), names)
    if now is None or now["name"] != step.hero.name:
        # Woanders gelandet, zum Beispiel in der Halle: den Helden neu suchen.
        now = _open_hero(bot, names, step.hero.name)
    if not confirmed:
        return False
    if now["aufstieg"] != step.next_tier:
        raise BotError(
            f"{step.hero.name}: Nach dem Aufstieg steht dort {now['aufstieg'] or 'nichts Lesbares'}"
        )
    _remember(bot, step, confirmed=True)
    _update_roster(bot, step)
    bot.note(f"{step.hero.name} ist aufgestiegen: {step.hero.ascension} -> {step.next_tier}")
    return True


def _too_few(screen: Screen, button: Line) -> bool:
    """Am Knopf stehen die Kopien, zum Beispiel "0/3". Reichen sie nicht, bleibt das Fenster zu."""
    near = [ln for ln in screen.lines if abs(ln.x - button.x) < 160 and abs(ln.y - button.y) < 90]
    amounts = [m for ln in near if (m := AMOUNT.fullmatch(ln.text.strip()))]
    return len(amounts) == 1 and int(amounts[0][1]) < int(amounts[0][2])


def _update_roster(bot: Bot, step: Step) -> None:
    """Der Scan soll den neuen Aufstieg kennen, sonst passt der nächste Vorschlag nicht."""
    data = store.load_roster(bot.data_dir)
    for hero in data.get("helden", []):
        if hero["name"] == step.hero.name:
            hero.update(aufstieg=step.next_tier, gleich_gelesen=1)
            store.write_json(bot.data_dir / store.ROSTER_FILE, data)


def lock(bot: Bot) -> str:
    """Warum der Bot gerade nicht selbst aufsteigen lassen darf, sonst nichts."""
    if not bot.config["aufstieg"]["automatisch"]:
        return "Automatische Aufstiege sind ausgeschaltet"
    try:
        last = _last(bot.data_dir)
    except (OSError, ValueError, KeyError, TypeError):
        return f"Keine Aufstiege: {LOG_FILE} ist nicht lesbar"
    if last and not last["bestaetigt"]:
        return (
            f"Keine Aufstiege: der letzte ({last['held']}) ist ungeklärt, bitte prüfen und {LOG_FILE} löschen"
        )
    return ""


def _last(folder: Path) -> dict:
    path = folder / LOG_FILE
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {name: data[name] for name in ("held", "bestaetigt")}


def _remember(bot: Bot, step: Step, confirmed: bool) -> None:
    store.write_json(
        bot.data_dir / LOG_FILE,
        {
            "tag": datetime.now().date().isoformat(),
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
    rows = [ln for ln in screen.lines if any(a < ln.y < b for a, b in RANK_ROWS) and match_rank(ln.text)]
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


def _confirm(bot: Bot, step: Step) -> bool:
    """Bestätigt den Aufstieg, wenn alles passt. Ob er geklappt hat, prüft erst _try."""
    screen = _open_panel(bot, step)
    bot.save_debug("aufstieg_vorher", screen)
    if against := objections(screen, step):
        bot.note(f"{step.hero.name} nicht aufgestiegen: {'; '.join(against)}")
        return False
    bot.sleep(1)
    screen = bot.look()  # zweimal lesen, ein Lesefehler wäre hier teuer
    if screen.popup() or objections(screen, step):
        bot.note(f"{step.hero.name} nicht aufgestiegen: Das Fenster las sich beim zweiten Mal anders")
        return False
    # Vorher notieren: Bricht hier etwas ab, bleibt der Bot gesperrt, bis ein Mensch nachgesehen hat.
    _remember(bot, step, confirmed=False)
    bot.tap(screen.find("Ascend", region=CONFIRM_AREA), wait=4)
    bot.save_debug("aufstieg_nachher")
    # Eine unbekannte Rückfrage lehnt handle_popup ab. Ihren Text kennen wir noch nicht.
    if bot.handle_popup() is not PopupResult.NONE:
        raise BotError(f"Beim Aufstieg von {step.hero.name} kam eine Rückfrage, Bild siehe Ordner debug.")
    bot.close_reward()
    return True


def _load(bot: Bot) -> tuple[guide.State, list[str]]:
    settings = bot.config["guide"]
    try:
        state = guide.load(
            bot.data_dir, settings["helden"], phase=settings["phase"], wishes=settings["ziele"]
        )
        names = store.hero_names(bot.data_dir)
    except (guide.GuideError, ValueError) as error:
        raise BotError(f"Ohne aktuellen Guide kein Aufstieg: {error}") from error
    return state, names


def _step(bot: Bot, state: guide.State) -> Step | None:
    if state.advice.step is None:
        for doubt in state.advice.doubts:
            bot.note(f"Kein Vorschlag: {doubt}")
    return state.advice.step


def _open_first(bot: Bot) -> None:
    open_hall(bot)
    if not bot.tap_point(first_hero(bot.look()), *HALL_LABELS, wait=4):
        raise BotError("Die Resonating Hall sieht anders aus als erwartet.")


def _browse(bot: Bot, names: list[str]) -> Iterator[dict | None]:
    """Blättert durch alle Helden. Nicht lesbare kommen als None."""
    seen: set[str] = set()
    unknown = repeated = 0
    for _ in range(MAX_HEROES):
        hero = read_hero(bot, bot.device.screenshot(), names)
        yield hero
        if hero is None:
            unknown += 1
            if unknown >= MAX_UNKNOWN:
                raise BotError("Drei Helden hintereinander nicht erkannt.")
        else:
            unknown = 0
            repeated = repeated + 1 if hero["name"] in seen else 0
            seen.add(hero["name"])
            if repeated >= 2:  # nicht bei Chippy und Hammie aufhören, sie können auch vorn stehen
                return
        bot.tap(NEXT_HERO, wait=1.5)


def _open_hero(bot: Bot, names: list[str], name: str) -> dict:
    _open_first(bot)
    for hero in _browse(bot, names):
        if hero and hero["name"] == name:
            return hero
    raise BotError(f"{name} wurde im Spiel nicht gefunden.")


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
