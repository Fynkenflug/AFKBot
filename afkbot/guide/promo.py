"""Sucht veröffentlichte Promo-Codes auf wenigen festen Webseiten (Plan 28).

Übernommen wird nur, was in einer Liste unter einer Überschrift wie "Active Codes" fett vorn steht und wie ein
Code aussieht. Aufbau der drei Seiten am 30.12.2026 im Browser angesehen.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from html.parser import HTMLParser

from .web import GuideError, download

log = logging.getLogger("afkbot")

SITES = (
    "https://www.ldshop.gg/blog/afk-Journey/afk-journey-codes.html",
    "https://beebom.com/afk-journey-codes/",
    "https://mmoculture.com/redeem-codes/afk-journey-redeem-codes/",
)
CODE = re.compile(r"[A-Za-z0-9]{5,20}")
VALID = re.compile(r"\b(?:active|new|working|latest)\b.*\bcodes\b", re.I)
EXPIRED = re.compile(r"\bexpired\b", re.I)
HEADINGS = ("h1", "h2", "h3", "h4")
MAX_PER_SITE = 30


class _Lists(HTMLParser):
    """Merkt sich je Abschnitt die fett gedruckten Anfänge der Listenpunkte."""

    def __init__(self) -> None:
        super().__init__()
        self.valid: list[str] = []
        self.expired: list[str] = []
        self._heading: str | None = None
        self._section = ""
        self._item: list[str] | None = None
        self._bold = False
        self._start = ""

    def handle_starttag(self, tag, attrs):
        if tag in HEADINGS:
            self._heading = ""
        elif tag == "li":
            self._item, self._start = [], ""
        elif tag in ("strong", "b") and self._item == []:
            self._bold = True

    def handle_endtag(self, tag):
        if tag in HEADINGS and self._heading is not None:
            self._section, self._heading = self._heading, None
        elif tag in ("strong", "b"):
            self._bold = False
        elif tag == "li" and self._item is not None:
            self._finish()

    def handle_data(self, data):
        if self._heading is not None:
            self._heading += data
        elif self._item is not None and data.strip():
            if self._bold:
                self._start += data
            else:
                self._item.append(data)

    def _finish(self) -> None:
        bold, plain = self._start.strip(), "".join(self._item or []).strip()
        self._item = None
        if EXPIRED.search(self._section):
            if CODE.fullmatch(bold or plain):
                self.expired.append(bold or plain)
        elif VALID.search(self._section) and CODE.fullmatch(bold):
            self.valid.append(bold)


def parse(html: str) -> tuple[list[str], list[str]]:
    """Gültige und abgelaufene Codes einer Seite."""
    parser = _Lists()
    parser.feed(html)
    return parser.valid[:MAX_PER_SITE], parser.expired


def find(load: Callable[[str], str] = download) -> list[str]:
    """Alle Codes, jeder einmal. Hält eine andere Seite einen Code für abgelaufen, kommt er zuletzt dran."""
    valid: dict[str, str] = {}
    expired: dict[str, str] = {}
    reached = 0
    for url in SITES:
        try:
            good, old = parse(load(url))
        except GuideError as error:
            log.warning("Codes: %s ist nicht erreichbar: %s", url.split("/")[2], error.__cause__ or error)
            continue
        reached += 1
        log.info("Codes: %d auf %s", len(good), url.split("/")[2])
        for code in good:
            valid.setdefault(code.upper(), code)
        for code in old:
            expired.setdefault(code.upper(), code)
    if not reached:
        raise GuideError("Keine der Webseiten mit Promo-Codes ist erreichbar.")
    # Eine Seite schreibt alles groß. Die Schreibweise mit kleinen Buchstaben ist dann die echte.
    spelled = {k: c if c != k else expired.get(k, c) for k, c in valid.items()}
    return [spelled[k] for k in sorted(spelled, key=lambda k: k in expired)]
