"""Liest config.toml und ergänzt fehlende Werte."""

from __future__ import annotations

import copy
import re
import tomllib
from pathlib import Path

DEFAULTS: dict[str, dict] = {
    "geraet": {"adresse": "", "adb_pfad": "", "paket": "com.farlightgames.igame.gp"},
    "leistung": {"kerne": 0, "ruecksicht": True, "leise": False},
    "ablauf": {
        "aufgaben": [
            "belohnungen", "freunde", "post", "dream_realm", "arena",
            "gilde", "events", "leveln", "ausruestung", "saison_stages", "quests", "helden_scan",
        ],
        "neustart_erlaubt": True,
        "merken": True,
    },
    "kampf": {
        "eigene_aufstellung_zuerst": True,
        "aufstellungen": 5,
        "versuche": 2,
        "bei_niederlage_aufhoeren": False,
        "auto_battle": False,
        "max_minuten": 60,
        "max_siege": 100,
    },
    "team": {"automatisch": True},
    "grafik": {"automatisch": False},
    "freunde": {"annehmen": True, "anfragen": False, "anfragen_pro_tag": 3, "loeschen": False, "inaktiv_tage": 14, "loeschen_pro_tag": 3, "behalten": []},
    "inventar": {"einschmelzen": True},
    "codes": {"automatisch": False, "suchen": True, "eigene": []},
    "dream_realm": {"max_kaempfe": 7},
    "arena": {"max_kaempfe": 5},
    "sanduhr": {"anzahl": 2},
    "aufstieg": {"automatisch": True, "alle_mit_kopien": True},
    "beschwoeren": {"probelauf": True, "bis_wunschliste": True, "wunschliste_einstellen": True, "pro_tag": 0, "nur_zehner": False},
    "diamanten": {"ausgeben": True, "reserve": 0, "pro_tag": 500, "sanduhr": True},
    "spielen": {"max_minuten": 0},
    "story": {"max_minuten": 20, "max_kaempfe": 20, "stages_freispielen": True, "team_auffuellen": True},
    "nebenquests": {"max_minuten": 30, "minuten_je_quest": 12, "max_kaempfe": 20},
    "truhen": {"in_spielen": False, "max_minuten": 30, "anzahl": 0, "geduld_minuten": 10, "melden": True},
    "tagesquests": {"erlaubt": ["belohnungen", "freunde", "post", "dream_realm", "arena"]},
    "helden": {"max_levelschritte": 50, "automatisch_scannen": True, "haupthelden_tauschen": True},
    "auto": {"max_stunden": 3, "bluestacks_beenden": True, "bilder_senden": True},
    "guide": {"aktiv": True, "scan_tage": 7, "phase": "auto", "helden": [], "ziele": []},
}  # fmt: skip


OWN_FILE = "eigene-config.toml"


def load(path: Path) -> dict[str, dict]:
    """Vorgaben, darüber config.toml und darüber eigene-config.toml aus demselben Ordner."""
    config = copy.deepcopy(DEFAULTS)
    for file in (path, path.with_name(OWN_FILE)):
        if file.is_file():
            _merge(config, file)
    _add_diamonds(config)
    return config


def _add_diamonds(config: dict[str, dict]) -> None:
    """Eingeschaltet gehört die Aufgabe von selbst zum Lauf, vor "quests": Ein Einkauf ist eine Tagesquest."""
    names = config["ablauf"]["aufgaben"]
    if config["diamanten"]["ausgeben"] and "diamanten" not in names:
        names.insert(names.index("quests") if "quests" in names else len(names), "diamanten")


def switch_diamonds(folder: Path, on: bool) -> None:
    """Setzt "ausgeben" in eigene-config.toml und lässt alles andere stehen."""
    line = f"ausgeben = {str(on).lower()}"
    path = folder / OWN_FILE
    text = path.read_text(encoding="utf-8-sig") if path.is_file() else ""
    header = re.search(r"^[ \t]*\[diamanten\][^\n]*$", text, re.M)
    if header is None:
        new = text.rstrip("\n") + f"\n\n[diamanten]\n{line}\n"
    else:
        rest = text[header.end() :]
        following = re.search(r"^[ \t]*\[", rest, re.M)
        end = following.start() if following else len(rest)
        section = re.sub(r"^[ \t]*ausgeben[ \t]*=.*\n?", "", rest[:end], flags=re.M)
        new = text[: header.end()] + f"\n{line}" + section + rest[end:]
    if tomllib.loads(new)["diamanten"]["ausgeben"] is not on:
        raise ValueError(f"{OWN_FILE} ließ sich nicht ändern")
    path.write_text(new.lstrip("\n"), encoding="utf-8")


def _merge(config: dict[str, dict], path: Path) -> None:
    try:
        # utf-8-sig: der Windows-Editor schreibt manchmal ein unsichtbares Startzeichen
        data = tomllib.loads(path.read_text(encoding="utf-8-sig"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise ValueError(
            f"{path.name} ist fehlerhaft: {error}\n"
            "Tipp: Windows-Pfade in einfache Anführungszeichen setzen: 'C:\\Ordner\\HD-Adb.exe'"
        ) from error
    for section, values in data.items():
        if section not in config or not isinstance(values, dict):
            raise ValueError(f"Unbekannter Abschnitt in {path.name}: [{section}]")
        for name, value in values.items():
            _set(config[section], section, name, value, path.name)


def _set(target: dict, section: str, name: str, value: object, file: str) -> None:
    if name not in target:
        raise ValueError(f"Unbekannte Einstellung in {file}: {section}.{name}")
    expected = type(target[name])
    if type(value) is not expected:
        raise ValueError(f"{section}.{name} in {file} hat den falschen Typ")
    if isinstance(value, list) and not all(isinstance(item, str) for item in value):
        raise ValueError(f"{section}.{name} in {file} darf nur Texte enthalten")
    target[name] = value
