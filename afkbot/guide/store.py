"""Speichert Rangliste, Heldennamen und den letzten Helden-Scan im Bot-Ordner."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

from .. import invest
from . import web
from .web import GuideError

RANKING_FILE = "guide.json"
ROSTER_FILE = "helden.json"
NAMES_FILE = "heldennamen.json"
NAMES_MAX_DAYS = 7
MAX_AGE_HOURS = 24


def key(name: str) -> str:
    """Vergleichsform eines Namens: "Elijah and Lailah" passt zu "Elijah & Lailah"."""
    return re.sub(r"[^a-z0-9]", "", name.lower().replace(" and ", "").replace(" und ", ""))


def write_json(path: Path, data: dict) -> None:
    """Schreibt erst daneben, damit ein Abbruch keine halbe Datei hinterlässt."""
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    temp.replace(path)


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def hero_names(root: Path, fetch=None, now=time.time) -> list[str]:
    """Alle Heldennamen des Spiels, höchstens einmal pro Woche geladen."""
    path = root / NAMES_FILE
    cache = _read_json(path)
    if cache.get("namen") and 0 <= now() - cache.get("geladen", 0) < NAMES_MAX_DAYS * 86400:
        return cache["namen"]
    try:
        names = web.parse_names((fetch or web.download)(web.HEROES_URL))
    except GuideError:
        if cache.get("namen"):
            return cache["namen"]
        raise
    write_json(path, {"geladen": now(), "namen": names})
    return names


def forget_scan(root: Path) -> None:
    """Die Helden bleiben bekannt, aber der Scan gilt als veraltet und läuft beim nächsten Mal neu."""
    if data := load_roster(root):
        write_json(root / ROSTER_FILE, data | {"gescannt": 0})


def unknown_heroes(root: Path, shown: int) -> int:
    """So viele Helden zeigt die Halle mehr, als der letzte Scan kennt. Dieselbe Zahl meldet er nur einmal."""
    data = load_roster(root)
    known = max(len(data["helden"]), data.get("gesehen", 0)) if data else shown
    if shown <= known:
        return 0
    write_json(root / ROSTER_FILE, data | {"gescannt": 0, "gesehen": shown})
    return shown - len(data["helden"])


def load_roster(root: Path) -> dict:
    """Ergebnis des letzten Scans oder ein leeres dict."""
    data = _read_json(root / ROSTER_FILE)
    try:
        for hero in data["helden"]:
            if hero["aufstieg"] not in (None, *invest.ASCENSIONS) or not isinstance(hero["name"], str):
                return {}
            if hero["ex"] is not None and not 0 <= hero["ex"] <= 29:
                return {}
        float(data["gescannt"])
    except (KeyError, TypeError, ValueError):
        return {}
    return data


def merge_heroes(roster: dict, own: list[invest.Hero]) -> list[invest.Hero]:
    """Scan plus Angaben aus config.toml. Was dort steht, hat Vorrang."""
    merged = {
        key(h["name"]): invest.Hero(h["name"], h["aufstieg"], h["ex"]) for h in roster.get("helden", [])
    }
    for hero in own:
        old = merged.get(key(hero.name), hero)
        merged[key(hero.name)] = invest.Hero(
            hero.name,
            hero.ascension or old.ascension,
            old.ex if hero.ex is None else hero.ex,
        )
    return list(merged.values())


def _load(path: Path) -> dict:
    cache = _read_json(path)
    try:
        if cache["helden"] and cache["stand"] and "links" in cache and float(cache["geprueft"]) >= 0:
            return cache
    except (ValueError, KeyError, TypeError):
        pass
    return {}


def refresh(path: Path, fetch=None, now=time.time) -> tuple[dict, str]:
    """Holt die Rangliste höchstens einmal am Tag. Gibt sie und eine evtl. Warnung zurück."""
    cache = _load(path)
    if cache and 0 <= now() - cache["geprueft"] < MAX_AGE_HOURS * 3600:
        return cache, ""
    try:
        fresh = web.parse((fetch or web.download)(web.URL))
    except GuideError as error:
        if cache:
            return cache, f"{error} Ich nutze die gespeicherte Liste."
        raise
    # "vorher" bleibt stehen, bis sich wirklich etwas ändert.
    changed = cache and cache["helden"] != fresh["helden"]
    fresh["vorher"] = cache["helden"] if changed else cache.get("vorher", {})
    fresh["geprueft"] = now()
    fresh["arten"] = cache.get("arten", {})
    write_json(path, fresh)
    return fresh, ""


def load_ranking(root: Path) -> dict[str, str]:
    """Gespeicherte Rangliste, bester zuerst, ohne etwas zu laden."""
    return _load(root / RANKING_FILE).get("helden") or {}


def load_kinds(root: Path) -> dict[str, str]:
    """Gespeicherte Seltenheit, Fraktion und Klasse je Held, ohne etwas zu laden."""
    return _load(root / RANKING_FILE).get("arten") or {}


def add_kinds(guide: dict, own: list[invest.Hero], path: Path, fetch=None, pause=time.sleep) -> None:
    """Lädt Seltenheit und Fraktion der eigenen Helden. Das ändert sich nie, also nur einmal."""
    kinds = guide.setdefault("arten", {})
    known = {key(name): name for name in guide["helden"]}
    names = [known[key(h.name)] for h in own if key(h.name) in known]
    todo = [n for n in dict.fromkeys(names) if len(kinds.get(n, "").split()) < 3 and n in guide["links"]]
    for i, name in enumerate(todo):
        if i:
            pause(1)  # die Seite nicht mit Anfragen überhäufen
        try:
            kinds[name] = web.parse_kind((fetch or web.download)(guide["links"][name]))
        except GuideError:
            break  # beim nächsten Lauf weiter
    if todo:
        write_json(path, guide)
