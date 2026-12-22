"""Lädt Rangliste und Heldenliste von gacha.gg und liest sie aus."""

from __future__ import annotations

import json
import re
import urllib.request
from datetime import datetime
from html.parser import HTMLParser

URL = "https://www.gacha.gg/afk-journey/tier-list"
HEROES_URL = "https://www.gacha.gg/afk-journey/characters"
MAX_BYTES = 10_000_000
MIN_HEROES = 20
ENTRY = re.compile(r"([\w&'’.\- ]{1,40}) \(([SABCD]) tier\)")
HERO_NAME = re.compile(r"[\w&'’.\- ]{1,40}")
HERO_LINK = re.compile(r"https://www\.gacha\.gg/afk-journey/characters/[a-z0-9-]{1,60}")
# Aus der Kurzbeschreibung der Heldenseite, z. B. "an S-Level Hypogean Tank hero"
HERO_KIND = re.compile(
    r"\b([AS]-Level) (Lightbearer|Wilder|Graveborn|Mauler|Celestial|Hypogean|Dimensional) "
    r"(Tank|Support|Warrior|Mage|Marksman|Rogue)\b"
)


class GuideError(Exception):
    """Die Rangliste war nicht erreichbar oder sieht anders aus als erwartet."""


class _JsonLd(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.blocks: list[str] = []
        self.description = ""
        self._inside = False

    def handle_starttag(self, tag, attrs):
        if tag == "meta" and dict(attrs).get("name") == "description":
            self.description = dict(attrs).get("content") or ""
        if tag == "script" and dict(attrs).get("type") == "application/ld+json":
            self._inside = True
            self.blocks.append("")

    def handle_endtag(self, tag):
        if tag == "script":
            self._inside = False

    def handle_data(self, data):
        if self._inside:
            self.blocks[-1] += data


def parse(html: str) -> dict:
    """Liest Datum und Rangliste ({Held: Stufe}, bester zuerst) aus der Seite."""
    parser = _JsonLd()
    parser.feed(html)
    for block in parser.blocks:
        try:
            page = json.loads(block)
            entries = page["mainEntity"]["itemListElement"]
            found = [ENTRY.fullmatch(e["name"].strip()) for e in entries]
            updated = datetime.fromisoformat(page["dateModified"])
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
        tiers = {m[1]: m[2] for m in found if m}
        links = {
            m[1]: e["url"]
            for m, e in zip(found, entries, strict=True)
            if m and HERO_LINK.fullmatch(str(e.get("url")))
        }
        if len(tiers) >= MIN_HEROES:
            return {"stand": updated.date().isoformat(), "helden": tiers, "links": links}
    raise GuideError("Die Rangliste sieht anders aus als erwartet. Die Seite wurde wohl umgebaut.")


def parse_kind(html: str) -> str:
    """Seltenheit, Fraktion und Klasse, z. B. "S-Level Hypogean Tank"."""
    parser = _JsonLd()
    parser.feed(html)
    match = HERO_KIND.search(parser.description)
    return " ".join(match.groups()) if match else ""


class _HeroLinks(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.names: list[str] = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        name = attrs.get("aria-label") or ""
        is_hero = tag == "a" and re.fullmatch(r"/afk-journey/characters/[a-z0-9-]+", attrs.get("href") or "")
        if is_hero and HERO_NAME.fullmatch(name) and name not in self.names:
            self.names.append(name)


def parse_names(html: str) -> list[str]:
    parser = _HeroLinks()
    parser.feed(html)
    if len(parser.names) < MIN_HEROES:
        raise GuideError("Die Heldenliste sieht anders aus als erwartet.")
    return parser.names


def download(url: str) -> str:
    request = urllib.request.Request(
        url, headers={"User-Agent": "AFKBot (+https://github.com/Fynkenflug/AFKBot)"}
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            data = response.read(MAX_BYTES + 1)
    except OSError as error:
        raise GuideError(f"Die Rangliste ist nicht erreichbar ({error}).") from error
    if len(data) > MAX_BYTES:
        raise GuideError("Die Seite der Rangliste ist unerwartet groß.")
    return data.decode("utf-8", errors="replace")
