"""Befehle: run, auto, spielen, zeitplan, discord, guide, check, screenshot, list."""

from __future__ import annotations

import argparse
import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import config as config_module
from . import discord, memory, play, schedule, testround
from .auto import auto, be_considerate, clean_debug, keep_awake, planned_tasks, update_guide, with_scan
from .bluestacks import BlueStacks
from .bot import Bot
from .device import Device
from .errors import BotError, DeviceError
from .runner import Run, single_instance
from .tasks import TASKS, graphics
from .vision import make_ocr_reader

log = logging.getLogger("afkbot")
ROOT = Path(__file__).resolve().parent.parent


def run_tasks(bot: Bot, names: list[str]) -> list[str]:
    """Führt Aufgaben nacheinander aus. Gibt die fehlgeschlagenen zurück."""
    bot.launch()
    if "grafik" not in names:
        graphics.once(bot)
    run = Run(names)
    run.execute(bot)
    return run.failed() + run.open()


def show_screen(bot: Bot) -> None:
    screen = bot.look()
    for line in screen.lines:
        print(f"{line.x:5} {line.y:5}  {line.text}")
    print(f"Hauptansicht erkannt: {'ja' if screen.is_overview() else 'nein'}")
    if popup := screen.popup():
        print(f"Popup erkannt: {popup.text}")


# Befehle, die nur einen verbundenen Bot brauchen
BOT_COMMANDS = {
    "check": show_screen,
    "screenshot": lambda bot: bot.save_debug("manuell"),
    "testrunde": testround.run,
}


def play_alone(config: dict) -> None:
    """Startet BlueStacks, falls nötig, und lässt den Bot selbst entscheiden."""
    limit = config["truhen"]["max_minuten"]
    config = play.settings(config)
    player, reader = BlueStacks(config["geraet"]), make_ocr_reader(config["leistung"]["kerne"])
    with_pictures = config["auto"]["bilder_senden"]
    keep_awake(True)
    try:
        path = play.run(
            lambda: Bot(player.connect(), reader, config, ROOT / "debug"),
            ROOT,
            config["spielen"]["max_minuten"],
            scan_days=config["guide"]["scan_tage"],
            chests=config["truhen"]["in_spielen"],
            chest_limit=limit,
            extra=("codes",) if config["codes"]["automatisch"] else (),
            late=("diamanten",) if config["diamanten"]["ausgeben"] else (),
            done_before=memory.recent(ROOT) if config["ablauf"]["merken"] else None,
            notify=lambda text, files: discord.notify(ROOT, text, files if with_pictures else []),
        )
    finally:
        keep_awake(False)
    log.info("Das Zeugnis steht in %s.", path.name)


def setup_discord() -> None:
    url = input("Webhook-Adresse aus Discord einfügen und Enter drücken: ")
    discord.save_url(ROOT, url)
    discord.send(
        url.strip(),
        "AFKBot ist verbunden. Hier meldet er sich, wenn er Hilfe braucht und wenn er fertig ist.",
    )
    print("Klappt. In Discord sollte eine Testnachricht stehen.")


def setup_schedule(value: str | None, config: dict) -> None:
    value = value or input("Uhrzeit für den täglichen Start, z. B. 06:00 (oder: aus): ")
    if value.strip().lower() == "aus":
        schedule.disable()
        print("Der tägliche Start ist ausgeschaltet.")
    else:
        when = schedule.enable(value, ROOT, config["auto"]["max_stunden"])
        print(f"Der Bot startet jetzt täglich um {when} Uhr. Der PC muss an und angemeldet sein.")


def setup_evening(value: str | None) -> None:
    value = value or input(f"Uhrzeit für die Sanduhr, Enter = {schedule.EVENING_TIME} (oder: aus): ")
    value = value.strip() or schedule.EVENING_TIME
    if value.lower() == "aus":
        schedule.disable_evening(ROOT)
        print("Der Abendlauf ist ausgeschaltet. Die Sanduhr gehört wieder zu 'belohnungen'.")
    else:
        when = schedule.enable_evening(value, ROOT)
        print(f"Die Sanduhr läuft jetzt täglich um {when} Uhr. Der PC muss an und angemeldet sein.")


def _logging() -> None:
    # Rotierend, damit die Datei im Dauerbetrieb nicht endlos wächst.
    file = RotatingFileHandler(ROOT / "afkbot.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    file.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%d.%m. %H:%M:%S"))
    logging.basicConfig(
        level=logging.WARNING, format="%(asctime)s %(message)s", datefmt="%H:%M:%S",
        handlers=[logging.StreamHandler(), file],
    )  # fmt: skip
    log.setLevel(logging.INFO)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="afkbot", description="Bot für AFK Journey")
    parser.add_argument("--config", type=Path, default=ROOT / "config.toml")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="Aufgaben ausführen")
    run.add_argument("aufgaben", nargs="*", help="leer = Liste aus config.toml")
    alone = sub.add_parser("auto", help="unbeaufsichtigter Lauf mit BlueStacks-Start und Bericht")
    alone.add_argument("aufgaben", nargs="*", help="leer = Liste aus den Einstellungen")
    sub.add_parser("spielen", help="allein spielen und am Ende ein Zeugnis schreiben")
    evening = sub.add_parser("sanduhr-zeitplan", help="Sanduhr täglich kurz vor dem Tageswechsel")
    evening.add_argument("uhrzeit", nargs="?", help="z. B. 23:50 oder aus")
    plan = sub.add_parser("zeitplan", help="täglichen Start einrichten oder ausschalten")
    plan.add_argument("uhrzeit", nargs="?", help="z. B. 06:00 oder aus")
    sub.add_parser("diamanten-an", help="Diamanten nach Plan ausgeben einschalten")
    sub.add_parser("diamanten-aus", help="Diamanten nach Plan ausgeben ausschalten")
    sub.add_parser("discord", help="Bericht über Discord einrichten")
    sub.add_parser("guide", help="eigene Helden mit der aktuellen Rangliste abgleichen")
    sub.add_parser("check", help="Verbindung testen und erkannte Texte zeigen (tippt nichts an)")
    sub.add_parser("screenshot", help="Bildschirmfoto in den Ordner debug speichern")
    sub.add_parser("testrunde", help="durch die offenen Tests führen und einen Bericht schreiben")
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
        return 0 if update_guide(config, ROOT) else 1
    if args.command == "discord":
        setup_discord()
        return 0
    if args.command in ("diamanten-an", "diamanten-aus"):
        on = args.command == "diamanten-an"
        config_module.switch_diamonds(ROOT, on)
        print("Eingeschaltet." if on else "Ausgeschaltet. Der Bot gibt keine Diamanten mehr aus.")
        return 0
    if args.command == "zeitplan":
        setup_schedule(args.uhrzeit, config)
        return 0

    if args.command == "sanduhr-zeitplan":
        setup_evening(args.uhrzeit)
        return 0
    return _play(args, config)


def _play(args: argparse.Namespace, config: dict) -> int:
    """Alles, wofür das Spiel gebraucht wird."""
    names = getattr(args, "aufgaben", None) or planned_tasks(config, ROOT)
    if unknown := [n for n in names if n not in TASKS]:
        raise ValueError(f"Unbekannte Aufgabe: {', '.join(map(str, unknown))}")
    # Der Abendlauf darf warten, bis ein anderer Lauf fertig ist.
    chosen = args.command == "auto" and args.aufgaben
    with single_instance(wait=45 * 60 if chosen else 0):
        clean_debug(ROOT / "debug")
        be_considerate(config["leistung"]["ruecksicht"], config["leistung"]["leise"])
        if args.command == "auto":
            return auto(config, ROOT, args.aufgaben)
        if args.command == "spielen":
            play_alone(config)
            if config["guide"]["aktiv"]:
                update_guide(config, ROOT)  # zeigt auch, wer als Nächstes aufsteigen soll
            return 0
        device = Device.connect(config["geraet"])
        log.info("Verbunden mit %s", device.address)
        bot = Bot(device, make_ocr_reader(config["leistung"]["kerne"]), config, ROOT / "debug")
        if args.command in BOT_COMMANDS:
            BOT_COMMANDS[args.command](bot)
            return 0
        keep_awake(True)  # sonst schläft der PC in einem langen Lauf ein
        try:
            failed = run_tasks(bot, with_scan(names, config, ROOT))
        finally:
            keep_awake(False)
        if config["guide"]["aktiv"]:
            update_guide(config, ROOT)
    if failed:
        log.warning("Fertig, aber nicht geklappt hat: %s", ", ".join(failed))
        return 2
    log.info("Alles fertig.")
    return 0
