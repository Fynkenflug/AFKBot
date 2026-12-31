"""Unbeaufsichtigter Lauf und was drumherum dazugehört."""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path

from . import discord, guide, memory
from .bluestacks import BlueStacks
from .bot import Bot
from .runner import Run, run_with_reconnect
from .tasks import portraits, roster
from .vision import make_ocr_reader

log = logging.getLogger("afkbot")

# Diese Aufgaben stellen ein Team auf oder richten sich nach dem Stand der Helden.
NEEDS_HEROES = {
    "story", "nebenquests", "stages", "stages_empfohlen", "saison_stages", "gilden_kampagne", "arena",
    "dream_realm", "tuerme", "truhen", "team_vorschau", "team_aufstellen", "aufstieg", "aufstieg_vorschau",
}  # fmt: skip


def update_guide(config: dict, root: Path) -> bool:
    """Ein Fehler beim Abgleich darf den eigentlichen Lauf nie stören."""
    try:
        own = config["guide"]
        log.info("%s", guide.update(root, own["helden"], phase=own["phase"], wishes=own["ziele"]))
    except (guide.GuideError, OSError, ValueError) as error:
        log.warning("Guide-Abgleich: %s", error)
        return False
    return True


def planned_tasks(config: dict, root: Path) -> list[str]:
    """Aufgaben aus config.toml, ohne das, was gerade erst erledigt wurde. Der lange Scan läuft nur bei Bedarf."""
    names = config["ablauf"]["aufgaben"]
    if roster.is_fresh(root, config["guide"]["scan_tage"]):
        names = [n for n in names if n != "helden_scan"]
    if not config["ablauf"]["merken"]:
        return names
    due = memory.still_due(names, memory.recent(root))
    if left_out := [n for n in names if n not in due]:
        log.info("Schon erledigt, lasse ich aus: %s", ", ".join(left_out))
    return due


def with_scan(names: list[str], config: dict, root: Path) -> list[str]:
    """Stellt helden_scan vor die erste Aufgabe, die eure Helden kennen muss, wenn der Scan fehlt oder alt ist."""
    first = next((i for i, name in enumerate(names) if name in NEEDS_HEROES), None)
    known = roster.is_fresh(root, config["guide"]["scan_tage"]) and portraits.load(root)
    if first is None or known or not config["helden"]["automatisch_scannen"]:
        return names
    if "helden_scan" in names[:first]:
        return names
    log.info("Für '%s' brauche ich eure Helden, deshalb scanne ich sie zuerst.", names[first])
    return [*names[:first], "helden_scan", *(n for n in names[first:] if n != "helden_scan")]


def keep_awake(active: bool) -> None:
    """Hält Windows während des Laufs wach. Der Bildschirm darf ausgehen."""
    if os.name == "nt":
        import ctypes

        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | (0x1 if active else 0))


def be_considerate(active: bool, quiet: bool = False) -> None:
    """Gibt dem Bot unter Windows eine niedrigere Priorität. BlueStacks und andere Programme gehen dann vor.

    quiet: Windows darf ihn zusätzlich im Energiesparmodus rechnen lassen, das ist leiser und langsamer.
    """
    if os.name == "nt" and (active or quiet):
        import ctypes

        kernel = ctypes.windll.kernel32
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        me = ctypes.c_void_p(kernel.GetCurrentProcess())
        kernel.SetPriorityClass(me, 0x4000)  # niedriger als normal
        # Windows 11 drosselt Programme, deren Fenster man nicht sieht. Das Lesen dauerte so vielleicht dreimal so
        # lange (30.12.2026). Version 1, Tempo selbst bestimmen, 0 = nicht drosseln.
        kernel.SetProcessInformation(me, 4, ctypes.byref((ctypes.c_uint32 * 3)(1, 1, int(quiet))), 12)


def auto(config: dict, root: Path, names: list[str] | None = None) -> int:
    """Unbeaufsichtigter Lauf: BlueStacks starten, spielen, berichten, aufräumen."""
    started = time.monotonic()
    run = Run(with_scan(names or planned_tasks(config, root), config, root))
    player = BlueStacks(config["geraet"])
    keep_awake(True)
    try:
        reader = make_ocr_reader(config["leistung"]["kerne"])
        run_with_reconnect(
            run,
            lambda: Bot(player.connect(), reader, config, root / "debug"),
            config["auto"]["max_stunden"] * 3600,
        )
        if config["guide"]["aktiv"] and not names:
            update_guide(config, root)
    except Exception as error:  # auch dann soll noch ein Bericht ankommen
        log.exception("Unerwarteter Fehler")
        run.aborted = f"Programmfehler: {error}"
    finally:
        keep_awake(False)
        if config["auto"]["bluestacks_beenden"]:
            player.close()
    text = discord.report(run, (time.monotonic() - started) / 60)
    log.info("%s", text)
    try:
        if url := discord.load_url(root):
            discord.send(url, text, discord.pictures(run) if config["auto"]["bilder_senden"] else [])
    except (discord.DiscordError, OSError) as error:
        log.error("Bericht: %s", error)
    return 2 if run.aborted or run.failed() else 0


def clean_debug(folder: Path, days: int = 14) -> None:
    """Löscht eigene Bildschirmfotos und Texte, die älter als zwei Wochen sind."""
    limit = time.time() - days * 86400
    for path in folder.glob("20*-*_*.*"):
        if path.suffix in (".png", ".txt") and path.stat().st_mtime < limit:
            path.unlink(missing_ok=True)
