"""Merkt sich, auf welchem Platz ihr in Dream Realm und Arena steht, und vergleicht mit dem Tag davor."""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta
from pathlib import Path

from .vision import LOWER, Screen

log = logging.getLogger("afkbot")

FILE = "plaetze.json"
DREAM_REALM, ARENA = "Dream Realm", "Arena"
NEW_DAY_HOUR = 1  # Der Spieltag wechselt um 1 Uhr


def dream_realm_rank(screen: Screen) -> str | None:
    """Der Platz vom Startbildschirm, zum Beispiel "Top 7.20% (Epic)"."""
    top = [m for ln in screen.lines if (m := re.search(r"Top\s*(\d+[.,]?\s?\d*)\s*%", ln.text))]
    if not top:
        return "noch kein Platz" if screen.find("Not Ranked", region=LOWER, contains=True) else None
    # Die Liga steht links neben "Results in ...", manchmal in derselben Zeile.
    row = [ln for ln in screen.lines if 140 < ln.y < 200 and ln.x < 500]
    leagues = [ln.text.split("Results")[0].strip() for ln in sorted(row, key=lambda ln: ln.x)]
    league = next((f" ({text})" for text in leagues if text), "")
    return f"Top {top[0][1].replace(' ', '').replace(',', '.')}%{league}"


def arena_rank(screen: Screen) -> str | None:
    """Rang und Punkte vom Ergebnis eines Kampfes, zum Beispiel "Adept I, 1339 von 1450 Punkten"."""
    for points in screen.lines:
        found = re.match(r"(\d{1,6})/(\d{1,6})", points.text)
        if not found or points.x < 700:
            continue
        for name in screen.lines:
            if name.x < 540 and abs(name.y - points.y) < 30 and re.search("[A-Za-z]{3}", name.text):
                return f"{name.text.strip()}, {found[1]} von {found[2]} Punkten"
    return None


def remember(folder: Path, mode: str, rank: str, now: datetime | None = None) -> str:
    """Speichert den Platz und gibt die Zeile für den Bericht zurück."""
    today = f"{(now or datetime.now()) - timedelta(hours=NEW_DAY_HOUR):%d.%m.}"
    known = load(folder)
    old = known.get(mode, {})
    before = old.get("vorher", "") if old.get("tag") == today else old.get("platz", "")
    known[mode] = {"platz": rank, "tag": today, "vorher": before}
    try:
        (folder / FILE).write_text(json.dumps(known, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError as error:
        log.warning("Der Platz ließ sich nicht merken: %s", error)
    return _line(mode, known[mode])


def lines(folder: Path) -> list[str]:
    """Alle bekannten Plätze für den Spielbericht."""
    return [f"{_line(mode, entry)} (Stand {entry['tag']})" for mode, entry in load(folder).items()]


def load(folder: Path) -> dict[str, dict[str, str]]:
    try:
        known = json.loads((folder / FILE).read_text(encoding="utf-8"))
        return {mode: e for mode, e in known.items() if e["platz"] and e["tag"]}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def _line(mode: str, entry: dict[str, str]) -> str:
    before = f", davor {entry['vorher']}" if entry.get("vorher") else ""
    return f"Platz {mode}: {entry['platz']}{before}"
