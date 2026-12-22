"""Befehle: run, auto, zeitplan, discord, guide, check, screenshot, list."""

from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import config as config_module
from . import discord, guide, schedule
from .bluestacks import BlueStacks
from .bot import Bot
from .device import Device
from .errors import BotError, DeviceError
from .runner import Run, run_with_reconnect, single_instance
from .tasks import TASKS, roster
from .vision import make_ocr_reader

log = logging.getLogger("afkbot")
ROOT = Path(__file__).resolve().parent.parent


def run_tasks(bot: Bot, names: list[str]) -> list[str]:
    """Führt Aufgaben nacheinander aus. Gibt die fehlgeschlagenen zurück."""
    bot.launch()
    run = Run(names)
    run.execute(bot)
    return run.failed() + run.open()


def update_guide(config: dict, root: Path = ROOT) -> bool:
    """Ein Fehler beim Abgleich darf den eigentlichen Lauf nie stören."""
    try:
        log.info("%s", guide.update(root, config["guide"]["helden"], phase=config["guide"]["phase"]))
    except (guide.GuideError, OSError, ValueError) as error:
        log.warning("Guide-Abgleich: %s", error)
        return False
    return True


def planned_tasks(config: dict) -> list[str]:
    """Aufgaben aus config.toml. Der lange Scan läuft nur, wenn die Liste veraltet ist."""
    names = config["ablauf"]["aufgaben"]
    if roster.is_fresh(ROOT, config["guide"]["scan_tage"]):
        names = [n for n in names if n != "helden_scan"]
    return names


def keep_awake(active: bool) -> None:
    """Hält Windows während des Laufs wach. Der Bildschirm darf ausgehen."""
    if os.name == "nt":
        import ctypes

        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | (0x1 if active else 0))


def auto(config: dict) -> int:
    """Unbeaufsichtigter Lauf: BlueStacks starten, spielen, berichten, aufräumen."""
    started = time.monotonic()
    run = Run(planned_tasks(config))
    player = BlueStacks(config["geraet"])
    keep_awake(True)
    try:
        reader = make_ocr_reader()
        run_with_reconnect(
            run,
            lambda: Bot(player.connect(), reader, config, ROOT / "debug"),
            config["auto"]["max_stunden"] * 3600,
        )
        if config["guide"]["aktiv"]:
            update_guide(config)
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
        if url := discord.load_url(ROOT):
            discord.send(url, text, discord.pictures(run) if config["auto"]["bilder_senden"] else [])
    except (discord.DiscordError, OSError) as error:
        log.error("Bericht: %s", error)
    return 2 if run.aborted or run.failed() else 0


def setup_discord() -> None:
    url = input("Webhook-Adresse aus Discord einfügen und Enter drücken: ")
    discord.save_url(ROOT, url)
    discord.send(url.strip(), "AFKBot ist verbunden. Hier kommen ab jetzt die Berichte.")
    print("Klappt. In Discord sollte eine Testnachricht stehen.")


def setup_schedule(value: str | None, config: dict) -> None:
    value = value or input("Uhrzeit für den täglichen Start, z. B. 06:00 (oder: aus): ")
    if value.strip().lower() == "aus":
        schedule.disable()
        print("Der tägliche Start ist ausgeschaltet.")
    else:
        when = schedule.enable(value, ROOT, config["auto"]["max_stunden"])
        print(f"Der Bot startet jetzt täglich um {when} Uhr. Der PC muss an und angemeldet sein.")


def _logging() -> None:
    # Rotierend, damit die Datei im Dauerbetrieb nicht endlos wächst.
    file = RotatingFileHandler(ROOT / "afkbot.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    file.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%d.%m. %H:%M:%S"))
    logging.basicConfig(
        level=logging.WARNING, format="%(asctime)s %(message)s", datefmt="%H:%M:%S",
        handlers=[logging.StreamHandler(), file],
    )  # fmt: skip
    log.setLevel(logging.INFO)


def clean_debug(folder: Path, days: int = 14) -> None:
    """Löscht eigene Bildschirmfotos und Texte, die älter als zwei Wochen sind."""
    limit = time.time() - days * 86400
    for path in folder.glob("20*-*_*.*"):
        if path.suffix in (".png", ".txt") and path.stat().st_mtime < limit:
            path.unlink(missing_ok=True)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="afkbot", description="Bot für AFK Journey")
    parser.add_argument("--config", type=Path, default=ROOT / "config.toml")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="Aufgaben ausführen")
    run.add_argument("aufgaben", nargs="*", help="leer = Liste aus config.toml")
    sub.add_parser("auto", help="unbeaufsichtigter Lauf mit BlueStacks-Start und Bericht")
    plan = sub.add_parser("zeitplan", help="täglichen Start einrichten oder ausschalten")
    plan.add_argument("uhrzeit", nargs="?", help="z. B. 06:00 oder aus")
    sub.add_parser("discord", help="Bericht über Discord einrichten")
    sub.add_parser("guide", help="eigene Helden mit der aktuellen Rangliste abgleichen")
    sub.add_parser("check", help="Verbindung testen und erkannte Texte zeigen (tippt nichts an)")
    sub.add_parser("screenshot", help="Bildschirmfoto in den Ordner debug speichern")
    sub.add_parser("list", help="alle Aufgaben zeigen")
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    args = _parser().parse_args(argv)
    if args.command == "list":
        for name, (description, _) in TASKS.items():
            print(f"{name:16} {description}")
        return 0

    _logging()
    try:
        config = config_module.load(args.config)
        return _dispatch(args, config)
    except KeyboardInterrupt:
        log.info("Abgebrochen.")
        return 130
    except (BotError, DeviceError, ValueError) as error:
        log.error("%s", error)
        return 1


def _dispatch(args: argparse.Namespace, config: dict) -> int:
    if args.command == "guide":
        return 0 if update_guide(config) else 1
    if args.command == "discord":
        setup_discord()
        return 0
    if args.command == "zeitplan":
        setup_schedule(args.uhrzeit, config)
        return 0

    names = getattr(args, "aufgaben", None) or planned_tasks(config)
    if unknown := [n for n in names if n not in TASKS]:
        raise ValueError(f"Unbekannte Aufgabe: {', '.join(map(str, unknown))}")
    with single_instance():
        clean_debug(ROOT / "debug")
        if args.command == "auto":
            return auto(config)
        device = Device.connect(config["geraet"])
        log.info("Verbunden mit %s", device.address)
        bot = Bot(device, make_ocr_reader(), config, ROOT / "debug")
        if args.command == "check":
            screen = bot.look()
            for line in screen.lines:
                print(f"{line.x:5} {line.y:5}  {line.text}")
            print(f"Hauptansicht erkannt: {'ja' if screen.is_overview() else 'nein'}")
            if popup := screen.popup():
                print(f"Popup erkannt: {popup.text}")
            return 0
        if args.command == "screenshot":
            bot.save_debug("manuell")
            return 0
        failed = run_tasks(bot, names)
        if config["guide"]["aktiv"]:
            update_guide(config)
    if failed:
        log.warning("Fertig, aber nicht geklappt hat: %s", ", ".join(failed))
        return 2
    log.info("Alles fertig.")
    return 0
