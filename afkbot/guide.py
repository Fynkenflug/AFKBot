"""Gleicht die eigenen Helden täglich mit einer aktuellen Rangliste aus dem Netz ab.

Das Ergebnis ist nur eine Empfehlung in guide.txt. Aus dem Netz wird nichts
übernommen, das den Bot im Spiel etwas antippen oder ausgeben lässt.
"""

from __future__ import annotations

import json
import re
import time
import urllib.request
from datetime import datetime, timezone
from difflib import get_close_matches
from html.parser import HTMLParser
from pathlib import Path

from . import invest

URL = "https://www.gacha.gg/afk-journey/tier-list"
HEROES_URL = "https://www.gacha.gg/afk-journey/characters"
ROSTER_FILE = "helden.json"
NAMES_FILE = "heldennamen.json"
NAMES_MAX_DAYS = 7
MAX_BYTES = 10_000_000
MAX_AGE_HOURS = 24
STALE_DAYS = 60
MIN_HEROES = 20
ENTRY = re.compile(r"([\w&'’.\- ]{1,40}) \(([SABCD]) tier\)")
ORDER = "SABCD"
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
        if tag == "a" and re.fullmatch(r"/afk-journey/characters/[a-z0-9-]+", attrs.get("href") or ""):
            if HERO_NAME.fullmatch(name) and name not in self.names:
                self.names.append(name)


def parse_names(html: str) -> list[str]:
    parser = _HeroLinks()
    parser.feed(html)
    if len(parser.names) < MIN_HEROES:
        raise GuideError("Die Heldenliste sieht anders aus als erwartet.")
    return parser.names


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
        names = parse_names((fetch or download)(HEROES_URL))
    except GuideError:
        if cache.get("namen"):
            return cache["namen"]
        raise
    write_json(path, {"geladen": now(), "namen": names})
    return names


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
    merged = {_key(h["name"]): invest.Hero(h["name"], h["aufstieg"], h["ex"]) for h in roster.get("helden", [])}
    for hero in own:
        old = merged.get(_key(hero.name), hero)
        merged[_key(hero.name)] = invest.Hero(
            hero.name,
            hero.ascension or old.ascension,
            old.ex if hero.ex is None else hero.ex,
        )
    return list(merged.values())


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


def _load(path: Path) -> dict:
    try:
        cache = json.loads(path.read_text(encoding="utf-8"))
        if cache["helden"] and cache["stand"] and "links" in cache and float(cache["geprueft"]) >= 0:
            return cache
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {}


def refresh(path: Path, fetch=download, now=time.time) -> tuple[dict, str]:
    """Holt die Rangliste höchstens einmal am Tag. Gibt sie und eine evtl. Warnung zurück."""
    cache = _load(path)
    if cache and 0 <= now() - cache["geprueft"] < MAX_AGE_HOURS * 3600:
        return cache, ""
    try:
        fresh = parse(fetch(URL))
    except GuideError as error:
        if cache:
            return cache, f"{error} Ich nutze die gespeicherte Liste."
        raise
    # "vorher" bleibt stehen, bis sich wirklich etwas ändert.
    changed = cache and cache["helden"] != fresh["helden"]
    fresh["vorher"] = cache["helden"] if changed else cache.get("vorher", {})
    fresh["geprueft"] = now()
    fresh["arten"] = cache.get("arten", {})
    path.write_text(json.dumps(fresh, ensure_ascii=False, indent=1), encoding="utf-8")
    return fresh, ""


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower().replace(" and ", "").replace(" und ", ""))


def add_kinds(guide: dict, own: list[invest.Hero], path: Path, fetch=download, pause=time.sleep) -> None:
    """Lädt Seltenheit und Fraktion der eigenen Helden. Das ändert sich nie, also nur einmal."""
    kinds = guide.setdefault("arten", {})
    known = {_key(name): name for name in guide["helden"]}
    names = [known[_key(h.name)] for h in own if _key(h.name) in known]
    names = [n for n in names if guide["helden"][n] in "SAB"]  # nur dort wird sie gebraucht
    todo = [n for n in dict.fromkeys(names) if len(kinds.get(n, "").split()) < 3 and n in guide["links"]]
    for i, name in enumerate(todo):
        if i:
            pause(1)  # die Seite nicht mit Anfragen überhäufen
        try:
            kinds[name] = parse_kind(fetch(guide["links"][name]))
        except GuideError:
            break  # beim nächsten Lauf weiter
    if todo:
        path.write_text(json.dumps(guide, ensure_ascii=False, indent=1), encoding="utf-8")


def report(
    guide: dict,
    own: list[invest.Hero],
    today: datetime | None = None,
    scanned: dict | None = None,
    wanted_phase: str = "auto",
) -> str:
    tiers: dict[str, str] = guide["helden"]
    kinds: dict[str, str] = guide.get("arten") or {}
    before: dict[str, str] = guide.get("vorher") or {}
    known = {_key(name): name for name in tiers}
    today = today or datetime.now(timezone.utc)
    age = (today.date() - datetime.fromisoformat(guide["stand"]).date()).days
    lines = [f"Rangliste vom {guide['stand']}, Quelle: {URL}"]
    if scanned:
        lines.append(
            f"Eure Helden: Scan vom {scanned['stand']}. Automatisch gelesen, bitte einmal prüfen, "
            "vor allem das + beim Aufstieg."
        )
    if age > STALE_DAYS:
        lines.append(f"Achtung: Die Liste ist {age} Tage alt und passt vielleicht nicht mehr.")

    mine = {
        known[_key(h.name)]: invest.Hero(known[_key(h.name)], h.ascension, h.ex)
        for h in own
        if _key(h.name) in known
    }
    missing = [h.name for h in own if _key(h.name) not in known]
    rank = {name: i for i, name in enumerate(tiers)}
    plan = [(mine[n], tiers[n], kinds.get(n, "")) for n in sorted(mine, key=rank.__getitem__)]

    if plan:
        phase = invest.find_phase(plan, own, wanted_phase)
        lines += ["", *invest.advice(phase)]
        if wanted_phase == "auto":
            lines.append("  Falls die Phase nicht stimmt: in config.toml bei [guide] phase festlegen.")
        if steps := invest.next_ascensions(plan, phase):
            lines += ["", "Nächste Aufstiege:", *steps]
        if steps := invest.next_steps(plan, phase):
            lines += ["", "Nächste Schritte bei der exklusiven Ausrüstung (EX):", *steps]
        lines += ["", "Deine Helden, wichtigste zuerst:"]
        # Bei vielen Helden die schwächeren nur aufzählen, sonst wird es unübersichtlich.
        short = [h.name for h, tier, _ in plan if tier in "CD"] if len(plan) > 15 else []
        for entry in plan:
            if entry[0].name not in short:
                lines += invest.describe(*entry, phase)
        if short:
            lines.append("  Stufe C und D, nichts Seltenes investieren: " + ", ".join(short))
        lines += [
            "",
            "Gold, Erfahrung und Hero Essence gehen in das gemeinsame Level, nicht in einzelne Helden.",
            f"{invest.STAND}. Die Ziele sind Faustregeln.",
        ]
        if any(h.ascension is None or h.ex is None for h, tier, _ in plan if tier in "SAB"):
            lines.append(
                'Für genaue Restkosten den Stand ergänzen, z. B. "Gunnar, Mythic+, EX5". '
                "Ohne Angabe rechne ich ab null."
            )
    else:
        lines += ["", "Die besten Helden laut Liste:"]
        lines += [f"  {tier}  {name}" for name, tier in list(tiers.items())[:10]]
    if not own:
        lines += ["", "Mit helden-scannen.bat lese ich eure Helden aus dem Spiel, dann plane ich für sie."]
    seen = {_key(h["name"]) for h in (scanned or {}).get("helden", [])}
    if weak := [n for n in missing if _key(n) in seen]:
        lines += ["", "Nicht unter den besten 100, nichts Seltenes investieren: " + ", ".join(weak)]
    for name in (n for n in missing if _key(n) not in seen):
        close = get_close_matches(_key(name), known, n=1, cutoff=0.7)
        hint = f" Meinst du {known[close[0]]}?" if close else " Schwächerer Held oder Tippfehler."
        lines.append(f"Nicht in der Liste: {name}.{hint}")

    moves = [
        f"  {name}: {before[name]} -> {tiers[name]} "
        + ("(besser)" if ORDER.index(tiers[name]) < ORDER.index(before[name]) else "(schlechter)")
        for name in (sorted(mine, key=rank.__getitem__) or list(tiers)[:20])
        if before.get(name, tiers[name]) != tiers[name]
    ]
    if moves:
        lines += ["", "Zuletzt geändert:", *moves]
    return "\n".join(lines)


def update(root: Path, own: list[str], fetch=download, pause=time.sleep, phase: str = "auto") -> str:
    """Aktualisiert die Liste und schreibt guide.txt."""
    if phase not in ("auto", *invest.PHASES):
        raise ValueError(f"guide.phase muss auto, {', '.join(invest.PHASES)} sein, nicht {phase!r}")
    roster = load_roster(root)
    heroes = merge_heroes(roster, [invest.parse_entry(text) for text in own])
    path = root / "guide.json"
    guide, warning = refresh(path, fetch)
    add_kinds(guide, heroes, path, fetch, pause)
    text = report(guide, heroes, scanned=roster, wanted_phase=phase) + (f"\n\nHinweis: {warning}" if warning else "")
    (root / "guide.txt").write_text(text + "\n", encoding="utf-8")
    return text
