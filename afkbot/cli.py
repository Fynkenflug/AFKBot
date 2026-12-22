"""Befehle: run, guide, check, screenshot, list."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from . import config as config_module
from . import guide
from .bot import Bot
from .device import Device
from .errors import BotError, DeviceError
from .tasks import TASKS, roster
from .vision import make_ocr_reader

log = logging.getLogger("afkbot")
ROOT = Path(__file__).resolve().parent.parent


def run_tasks(bot: Bot, names: list[str]) -> list[str]:
    """Führt Aufgaben nacheinander aus. Gibt die fehlgeschlagenen zurück."""
    failed = []
    bot.launch()
    for name in names:
        log.info("== %s ==", TASKS[name][0])
        try:
            TASKS[name][1](bot)
        except BotError as error:
            log.error("%s: %s", name, error)
            failed.append(name)
            bot.save_debug(f"fehler_{name}")
    try:
        bot.goto_overview()
    except BotError as error:
        log.warning("%s", error)
    return failed


def update_guide(config: dict, root: Path = ROOT) -> bool:
    """Ein Fehler beim Abgleich darf den eigentlichen Lauf nie stören."""
    try:
        log.info("%s", guide.update(root, config["guide"]["helden"], phase=config["guide"]["phase"]))
    except (guide.GuideError, OSError, ValueError) as error:
        log.warning("Guide-Abgleich: %s", error)
        return False
    return True


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="afkbot", description="Bot für AFK Journey")
    parser.add_argument("--config", type=Path, default=ROOT / "config.toml")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="Aufgaben ausführen")
    run.add_argument("aufgaben", nargs="*", help="leer = Liste aus config.toml")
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

    handlers = [logging.StreamHandler(), logging.FileHandler(ROOT / "afkbot.log", encoding="utf-8")]
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(message)s", datefmt="%H:%M:%S", handlers=handlers)
    log.setLevel(logging.INFO)
    try:
        config = config_module.load(args.config)
        if args.command == "guide":
            return 0 if update_guide(config) else 1
        names = getattr(args, "aufgaben", None) or config["ablauf"]["aufgaben"]
        if unknown := [n for n in names if n not in TASKS]:
            raise ValueError(f"Unbekannte Aufgabe: {', '.join(map(str, unknown))}")
        # Der lange Scan läuft im Standardlauf nur, wenn die Liste veraltet ist.
        if args.command == "run" and not args.aufgaben:
            if roster.is_fresh(ROOT, config["guide"]["scan_tage"]):
                names = [n for n in names if n != "helden_scan"]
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
    except KeyboardInterrupt:
        log.info("Abgebrochen.")
        return 130
    except (BotError, DeviceError, ValueError) as error:
        log.error("%s", error)
        return 1
    if failed:
        log.warning("Fertig, aber nicht geklappt hat: %s", ", ".join(failed))
        return 2
    log.info("Alles fertig.")
    return 0
