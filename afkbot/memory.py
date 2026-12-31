"""Merkt sich, was heute schon erledigt ist, damit ein neuer Start es nicht noch einmal öffnet.

Die Zeiten stehen in abgeholt.json. Ein neuer Tag im Spiel (0 Uhr UTC) macht alles wieder fällig. Wer eine Aufgabe
beim Namen nennt, etwa "run post", bekommt sie immer.
"""

from __future__ import annotations

import json
import logging
import re
import time
from datetime import UTC, datetime
from pathlib import Path

log = logging.getLogger("afkbot")

FILE = "abgeholt.json"
HOUR, DAY = 3600, 86400
# So lange lohnt sich ein zweiter Besuch nicht. DAY: erst am nächsten Tag im Spiel wieder.
PAUSES = {
    "belohnungen": 2 * HOUR,
    "geschenke": 2 * HOUR,
    "beschwoeren": 2 * HOUR,
    "post": 4 * HOUR,
    "freunde": 4 * HOUR,
    "gilde": 4 * HOUR,
    "events": 4 * HOUR,
    "arena": DAY,
    "dream_realm": DAY,
    "codes": DAY,
    "inventar": DAY,
}
# Diese lohnen sich wieder, sobald davor etwas anderes gelaufen ist.
AFTERWARDS = {"quests": 2 * HOUR, "aufstieg": 2 * HOUR, "leveln": 2 * HOUR, "ausruestung": 2 * HOUR}
# Mit so einer Meldung ist die Aufgabe nicht sicher fertig.
UNSURE = re.compile(r"Ordner debug|unklar|Probelauf", re.I)


def _load(folder: Path) -> dict[str, float]:
    try:
        data = json.loads((folder / FILE).read_text(encoding="utf-8"))
        return {str(name): float(when) for name, when in data.items()}
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


def remember(folder: Path, name: str, notes: list[str], now: float | None = None) -> None:
    if name not in PAUSES and name not in AFTERWARDS:
        return
    if any(UNSURE.search(note) for note in notes):
        return
    data = _load(folder) | {name: time.time() if now is None else now}
    try:
        (folder / FILE).write_text(json.dumps(data, indent=1), encoding="utf-8")
    except OSError as error:
        log.warning("%s ließ sich nicht schreiben: %s", FILE, error)


def recent(folder: Path, now: float | None = None) -> dict[str, float]:
    """Was noch nicht wieder dran ist, und vor wie vielen Sekunden es erledigt war."""
    now = time.time() if now is None else now
    today = datetime.fromtimestamp(now, UTC).date()
    pauses = PAUSES | AFTERWARDS
    return {
        name: now - when
        for name, when in _load(folder).items()
        if 0 <= now - when < pauses.get(name, 0) and datetime.fromtimestamp(when, UTC).date() == today
    }


def still_due(names: list[str], done: dict[str, float]) -> list[str]:
    """Lässt weg, was schon erledigt ist."""
    due: list[str] = []
    for name in names:
        if name not in done or (name in AFTERWARDS and due):
            due.append(name)
    return due
