"""Unbeaufsichtigter Lauf und was drumherum dazugehört."""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path

from . import discord, guide
from .bluestacks import BlueStacks
from .bot import Bot
from .runner import Run, run_with_reconnect
from .tasks import roster
from .vision import make_ocr_reader

log = logging.getLogger("afkbot")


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
    """Aufgaben aus config.toml. Der lange Scan läuft nur, wenn die Liste veraltet ist."""
    names = config["ablauf"]["aufgaben"]
    if roster.is_fresh(root, config["guide"]["scan_tage"]):
        names = [n for n in names if n != "helden_scan"]
    return names


def keep_awake(active: bool) -> None:
    """Hält Windows während des Laufs wach. Der Bildschirm darf ausgehen."""
    if os.name == "nt":
        import ctypes

        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | (0x1 if active else 0))


def auto(config: dict, root: Path, names: list[str] | None = None) -> int:
    """Unbeaufsichtigter Lauf: BlueStacks starten, spielen, berichten, aufräumen."""
    started = time.monotonic()
    run = Run(names or planned_tasks(config, root))
    player = BlueStacks(config["geraet"])
    keep_awake(True)
    try:
        reader = make_ocr_reader()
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
