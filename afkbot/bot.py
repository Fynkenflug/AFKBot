"""Grundfunktionen, auf denen alle Aufgaben aufbauen."""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from enum import Enum, auto
from pathlib import Path

import cv2

from .errors import BotError, NotAvailable, SetupError
from .vision import BAR, FULL, HEIGHT, LOWER, WIDTH, Line, Popup, Reader, Region, Screen, matches

log = logging.getLogger("afkbot")

# Feste Punkte der Menüleiste (1080 x 1920)
AFK_PROGRESS = (90, 1830)
BATTLE_MODES = (460, 1830)
GUILD = (769, 1850)
MENU = (990, 1840)
CENTER = (540, 960)

# Popups mit diesen Wörtern werden nie bestätigt.
SPENDING = re.compile(
    r"diamond|crystal|\bgold\b|\bgems?\b|acorn|\bspend|purchas|\bbuy\b|exchange|recharge|top.?up|\bcosts?\b"
    r"|\buse\s+(?:x?\d|to\b)|\bfor\s+x?\d+\s*\?|[€$£¥₩]",
    re.I,
)
# Preisschilder und Kaufknöpfe: In ihrer Nähe tippt der Bot nie auf feste Punkte.
PRICE = re.compile(r"[€$£¥₩]\s*\d|\d\s*[€$£¥₩]|\b(?:USD|EUR|CHF)\b|purchas|\bbuy\b|recharge|top.?up", re.I)
PRICE_DISTANCE = 220
# Rückfragen, die nur an einer bestimmten Stelle bestätigt werden dürfen.
COPY_POPUPS = re.compile(r"formation|line-?up|artifact|overwrite|replace", re.I)
NETWORK_POPUPS = re.compile(r"network|connection|reconnect|battle data", re.I)
# Harmlose Rückfragen, die bestätigt werden dürfen.
HARMLESS = (
    "has been refreshed. Please",  # Tageswechsel im Legend Trial, nur ein Hinweis
    "activated any Season Faction Talent",
    "No hero is placed on the Talent Buff",
    "Your formation is incomplete",
    "Blessed Heroes are not deployed",
    "Skip this battle",
    "Use a free Instant AFK attempt",
    "Keep challenging this stage",
    "Are you sure you want to skip this part of the story line",
)
# Zahlen, die kein Preis sind: "120 minutes", "Remaining attempts: 3", "2/5" und
# "Free attempt +2 in 03:44:59" (Sanduhr im echten Spiel, 22.12.2026).
# Eine nackte Zahl wie in "free attempt 50" zählt nicht dazu, sie könnte ein Preis sein.
COUNTS = re.compile(
    r"\d+\s*(?:minutes?|hours?|days?)|\d+\s*/\s*\d+"
    r"|attempts?\s*:\s*\d{1,2}(?!\d)|(?:remaining|challenge)\s+attempts?\s*\d{1,2}(?!\d)"
    r"|Free attempts?\s*\+\s*\d\s*in\s*\d{1,2}:\d{2}:\d{2}",
    re.I,
)
# Bekannte Rückfragen, die abgelehnt werden.
UNWANTED = (
    "exit the game",
    "want to exit",
    "Heading to Homestead",
    "Heading to World",
    "Turn off Auto Battle mode",
    "Enjoying our game",  # Bitte um eine Bewertung, "Next Time" schließt sie
)


SAME_MOMENT = 0.2  # Sekunden, in denen ein zweiter Blick dasselbe zeigt wie der erste


@dataclass
class Effort:
    """Womit der Bot seine Zeit verbringt. Steht nach jeder Aufgabe im Protokoll."""

    pictures: int = 0
    picture_seconds: float = 0
    reads: int = 0
    read_seconds: float = 0

    def __str__(self) -> str:
        return (
            f"{self.pictures} Bilder in {self.picture_seconds:.0f} s, "
            f"{self.reads} Mal gelesen in {self.read_seconds:.0f} s"
        )


class PopupResult(Enum):
    NONE = auto()
    CONFIRMED = auto()
    DECLINED = auto()
    COSTS = auto()
    CLOSED = auto()  # nur ein Hinweis ohne Frage


GUIDE_NEXT = (926, 1094)  # Pfeil rechts neben den Karten mit neuen Spielregeln


def bar_gone(before: Screen, after: Screen) -> bool:
    """Ist am unteren Rand ein ganz anderes Bild als vorher in der Hauptansicht?"""
    strip = slice(1780, 1910)
    return (
        float(cv2.absdiff(before.image[strip], after.image[strip]).mean()) > 50
    )  # gemessen: Hauptansicht bis 30, andere Seiten ab 68


class Bot:
    def __init__(
        self,
        device,
        reader: Reader,
        config: dict[str, dict],
        debug_dir: Path = Path("debug"),
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.device = device
        self.reader = reader
        self.config = config
        self.debug_dir = debug_dir
        self.data_dir = debug_dir.parent
        self.notes: list[str] = []  # Ergebnisse der laufenden Aufgabe für den Bericht
        self.picture: Path | None = None  # Bild zu einer Bitte um Hilfe
        self.stay = False  # am Ende des Laufs nicht zur Hauptansicht, hier spielt ein Mensch weiter
        self.done: set[str] = set()  # Aufgaben, die in diesem Lauf schon geklappt haben
        self.speed_failed: set[tuple[int, int]] = set()  # siehe tasks/speed.py
        self._seen: Screen | None = None  # gilt nur, bis der Bot tippt oder wartet
        self._seen_at = 0.0
        self.effort = Effort()
        self._sleep = sleep
        self.clock = clock

    def sleep(self, seconds: float) -> None:
        self._seen = None
        self._sleep(seconds)

    def note(self, text: str) -> None:
        log.info("%s", text)
        self.notes.append(text)

    # ---- Sehen und Tippen ----

    def look(self) -> Screen:
        for _ in range(3):
            screen = self._look()
            if not screen.account_page():
                return screen
            log.warning("Die Kontoseite ist offen, gehe zurück ohne etwas anzutippen.")
            self.back()
        raise BotError("Die Kontoseite des Spiels ist offen. Bitte von Hand schließen.")

    def _look(self) -> Screen:
        if self._seen is not None and self.clock() - self._seen_at < SAME_MOMENT:
            return self._seen  # zweimal hintereinander hinsehen, ohne dass etwas passiert ist
        image = self._picture()
        height, width = image.shape[:2]
        if (width, height) != (WIDTH, HEIGHT):
            raise SetupError(
                f"Falsche Auflösung {width}x{height}. In BlueStacks unter "
                "Einstellungen > Anzeige Hochformat 1080 x 1920 einstellen."
            )
        self._seen = Screen(image, self._read(image))
        self._seen_at = self.clock()
        return self._seen

    def glance(self) -> Screen:
        """Nur das Bild ohne Texterkennung. Das geht viel schneller, etwa beim Warten und Suchen."""
        return Screen(self._picture())

    def _picture(self):
        start = time.perf_counter()
        try:
            return self.device.screenshot()
        finally:
            self.effort.pictures += 1
            self.effort.picture_seconds += time.perf_counter() - start

    def _read(self, image) -> list[Line]:
        start = time.perf_counter()
        try:
            return self.reader(image)
        finally:
            self.effort.reads += 1
            self.effort.read_seconds += time.perf_counter() - start

    def tap(self, target: Line | tuple[int, int], wait: float = 1.5) -> None:
        x, y = (target.x, target.y) if isinstance(target, Line) else target
        self._seen = None
        self.device.tap(x, y)
        self.sleep(wait)

    @staticmethod
    def price_near(screen: Screen, point: tuple[int, int], sideways: int = WIDTH) -> bool:
        """Ein Preisschild zählt auf gleicher Höhe in der ganzen Breite, außer sideways ist kleiner."""
        return any(
            PRICE.search(ln.text)
            and abs(ln.y - point[1]) < PRICE_DISTANCE
            and abs(ln.x - point[0]) <= sideways
            for ln in (*screen.lines, *screen.faint)
        )

    def tap_point(
        self, point: tuple[int, int], *expected: str, wait: float = 1.5, sideways: int = WIDTH
    ) -> bool:
        """Tippt auf einen festen Punkt, aber nur auf dem erwarteten Bildschirm.

        Ohne einen der erwarteten Texte oder mit einem Preisschild in der Nähe passiert nichts.
        Ist kein Text angegeben, zählt nur das Preisschild.
        """
        screen = self.look()
        if expected and screen.find(*expected, contains=True) is None:
            log.info("Unerwarteter Bildschirm, tippe nicht auf %s.", point)
            return False
        if self.price_near(screen, point, sideways):
            log.warning("Preisschild in der Nähe, tippe nicht auf %s.", point)
            return False
        self.tap(point, wait)
        return True

    def close_reward(self, timeout: float = 4) -> bool:
        """Schließt ein Belohnungsfenster, falls eins offen ist."""
        return self.tap_text("Tap to close", contains=True, timeout=timeout)

    def back(self, wait: float = 1.5) -> None:
        self._seen = None
        self.device.back()
        self.sleep(wait)

    def wait_until(self, check: Callable[[Screen], object], timeout: float = 15):
        """Schaut wiederholt hin, bis check etwas liefert. Sonst None."""
        end = self.clock() + timeout
        while True:
            if result := check(self.look()):
                return result
            if self.clock() >= end:
                return None
            self.sleep(1)

    def wait_for(
        self, *texts: str, region: Region = FULL, contains: bool = False, timeout: float = 15
    ) -> Line | None:
        return self.wait_until(lambda s: s.find(*texts, region=region, contains=contains), timeout)

    def need(self, *texts: str, **kwargs) -> Line:
        if hit := self.wait_for(*texts, **kwargs):
            return hit
        raise BotError(f"'{texts[0]}' nicht gefunden. Ist die Spielsprache Englisch?")

    def tap_text(self, *texts: str, wait: float = 1.5, **kwargs) -> bool:
        if hit := self.wait_for(*texts, **kwargs):
            self.tap(hit, wait)
            return True
        return False

    # ---- Popups ----

    def handle_popup(
        self, screen: Screen | None = None, expected: re.Pattern[str] | None = None
    ) -> PopupResult:
        """Beantwortet ein Popup. Bestätigt wird nur, was bekannt oder hier erwartet ist.

        Eine Zahl oder ein Symbol könnte ein Preis sein, dann lehnt der Bot auch
        bekannte Fragen ab. Erwartete müssen außerdem vollständig lesbar sein.
        """
        screen = screen or self.look()
        if self.turn_guide_card(screen):
            return PopupResult.CLOSED
        popup = screen.popup()
        if popup is None:
            return PopupResult.NONE
        if SPENDING.search(popup.text):
            log.info("Popup kostet etwas, lehne ab: %s", popup.text)
            self._decline(popup)
            return PopupResult.COSTS
        if any(self._contains(popup.text, t) for t in UNWANTED):
            self._decline(popup)
            return PopupResult.DECLINED
        harmless = any(self._contains(popup.text, t) for t in HARMLESS)
        fits = bool(expected and expected.search(popup.text))
        price = popup.icon or re.search(r"\d", COUNTS.sub("", popup.text))
        if not price and (harmless or (fits and not popup.faint)):
            # Die Frage der Sanduhr muss jedes Mal kommen: Nur an ihr erkennt der Bot,
            # ob der Versuch noch kostenlos ist.
            if harmless and popup.checkbox and not self._contains(popup.text, "Instant AFK"):
                self.tap(popup.checkbox, wait=0.5)
            self.tap(popup.confirm)
            return PopupResult.CONFIRMED
        log.warning("Unbekanntes oder verdächtiges Popup, lehne ab: %s", popup.text or "(kein Text erkannt)")
        self.save_debug("unbekanntes_popup", screen)
        self._decline(popup)
        return PopupResult.DECLINED

    @staticmethod
    def _contains(text: str, wanted: str) -> bool:
        if matches(text, wanted, contains=True):
            return True
        # Wortweise vergleichen, damit ein einzelner Lesefehler nicht stört.
        have, need = text.split(), wanted.split()
        return any(
            matches(" ".join(have[i : i + len(need)]), wanted) for i in range(len(have) - len(need) + 1)
        )

    def _decline(self, popup: Popup) -> None:
        if popup.cancel:
            self.tap(popup.cancel)
        else:
            self.back()

    # ---- Navigation ----

    def launch(self) -> None:
        """Startet das Spiel oder holt es in den Vordergrund."""
        if self.device.game_running():
            self.device.start_game()
            self.sleep(3)
        else:
            self.ensure_game()

    def ensure_game(self) -> None:
        if not self.device.game_running():
            log.info("Starte AFK Journey ...")
            self._start_and_wait()

    def _start_and_wait(self) -> None:
        self.device.start_game()
        end = self.clock() + 300
        self.sleep(20)
        while self.clock() < end:
            image = self.device.screenshot()
            if image.shape[:2] == (HEIGHT, WIDTH):
                screen = Screen(image, self.reader(image))
                if screen.is_overview():
                    return
                if self.handle_popup(screen) is PopupResult.NONE and not self._close(screen):
                    if self.price_near(screen, CENTER) or screen.account_page():
                        self.back()  # Werbeangebot oder Kontoseite
                    else:
                        self.tap(CENTER)  # Startbildschirm: zum Spielen antippen
            self.sleep(4)
        self.look()  # meldet eine falsche Auflösung verständlich
        raise BotError("Das Spiel ist nach 5 Minuten noch nicht bereit.")

    def turn_guide_card(self, screen: Screen) -> bool:
        """Neue Spielregeln erklärt das Spiel auf Karten wie "1/4". Blättert eine weiter oder schließt sie.

        Ihre Belohnung ist da schon verbucht. "Zurück" allein schließt sie erst auf der letzten Seite: Am
        27.12.2026 ("Crystal Defense") und 29.12.2026 ("Elite Gruglin") startete der Bot das Spiel neu.
        """
        if not screen.find("Guide entry unlocked", contains=True):
            return False
        pages = [m for ln in screen.lines if (m := re.search(r"(\d)\s*/\s*(\d)", ln.text))]
        if pages and int(pages[0][1]) < int(pages[0][2]):
            self.tap(GUIDE_NEXT)
        else:
            self.back()
        return True

    def _close(self, screen: Screen) -> bool:
        if self.turn_guide_card(screen):
            return True
        if screen.find("Find Your Place", contains=True) and (go := screen.find("Go", region=LOWER)):
            # Werbung für Gilden. "Zurück" half am 29.12.2026 nicht. Einer Gilde tritt der Bot dahinter nicht bei.
            self.save_debug("gilde_werbung", screen)
            self.tap(go, wait=3)
            return True
        hit = (
            screen.find("Tap to close", contains=True)
            or screen.find("Close", region=(0, 0.4, 1, 1))
            or screen.find("Skip", region=(0.8, 0.9, 1, 1))  # Zwischenszene der Story
        )
        if hit:
            self.tap(hit)
        return hit is not None

    def goto_overview(self) -> None:
        """Geht zurück zur Hauptansicht, egal wo der Bot gerade ist."""
        for round_ in range(2):
            self.ensure_game()
            asked_to_exit = False
            for _ in range(15):
                screen = self.look()
                # Nur in der Hauptansicht führt "Zurück" zur Frage, ob das Spiel beendet werden soll.
                if screen.is_overview() or (asked_to_exit and screen.has_bar() and not screen.menu_open()):
                    return
                popup = screen.popup()
                asked_to_exit = popup is not None and "exit the game" in popup.text.lower()
                if self.handle_popup(screen) is PopupResult.NONE and not self._close(screen):
                    self.back()
            if round_ == 0:
                self.save_debug("verlaufen")
                if not self.config["ablauf"]["neustart_erlaubt"]:
                    break
                log.warning("Finde nicht zurück, starte das Spiel neu.")
                self.device.stop_game()
                self.sleep(3)
        raise BotError("Die Hauptansicht wurde nicht gefunden.")

    def open_menu(self, *entries: str) -> None:
        """Öffnet einen Eintrag im Menü unten rechts. Mehrere Namen: Der erste gefundene zählt."""
        if not self.look().menu_open():
            self.open_from_overview(MENU, "Menü")
        # Bei offenem Menü liegt auf dem Punkt MENU ein Hinweis-Knopf, also nicht noch einmal tippen.
        if not self.wait_until(lambda s: s.menu_open(), timeout=8):
            raise BotError("Das Menü hat sich nicht geöffnet.")
        hit = self.wait_for(*entries, timeout=4)
        if hit is None:
            self.save_debug("menueeintrag_fehlt")
            raise NotAvailable(f"'{entries[0]}' fehlt im Menü, vermutlich noch nicht freigeschaltet")
        self.tap(hit, wait=2.5)

    def open_from_overview(self, point: tuple[int, int], name: str, label: str | None = None) -> None:
        """Tippt in der Menüleiste und wiederholt das, falls ein Tipp verloren geht."""
        self.goto_overview()
        bar = self.glance()
        if label and self.look().find(label, region=BAR, contains=True) is None:
            raise NotAvailable(f"'{name}' fehlt in der Leiste, vermutlich noch nicht freigeschaltet")
        # Ist der Knopf dunkel, liegt ein Schloss darauf. Drei Versuche kosteten dort über eine Minute.
        for _ in range(1 if label and self._looks_locked(point) else 3):
            self.tap(point, wait=1)
            screen = self.look()
            # Kurzer Hinweis wie "Unlocks at ...". Er zählt nur, solange die Hauptansicht noch da ist:
            # Auch auf einem geöffneten Bildschirm kann das Wort stehen.
            if screen.is_overview() and screen.find("unlock", contains=True):
                raise NotAvailable(f"'{name}' ist noch nicht freigeschaltet")
            if not screen.is_overview() or self.wait_until(lambda s: not s.is_overview(), timeout=8):
                self.sleep(1)
                if bar_gone(bar, self.glance()):
                    return  # das sieht er auch ohne noch einmal zu lesen
                self.sleep(1)
                # Einmal kann nur die Leiste kurz unlesbar gewesen sein.
                if not self.look().is_overview():
                    return
            log.info("'%s' ist noch zu, tippe noch einmal.", name)
        if label:  # sichtbar, reagiert aber auch nach drei Tipps nicht
            self.save_debug("gesperrt")
            raise NotAvailable(f"'{name}' reagiert nicht, vermutlich noch nicht freigeschaltet")
        raise BotError(f"'{name}' hat sich nicht geöffnet.")

    def _looks_locked(self, point: tuple[int, int]) -> bool:
        """Offene Symbole in der Leiste sind zu mindestens 24 % hell, das der gesperrten Gilde gar nicht."""
        x = point[0]
        icon = self.look().image[1775:1865, x - 35 : x + 35].min(axis=2)
        return bool((icon > 190).mean() < 0.05)

    def open_battle_mode(self, *names: str, tab: str | None = None) -> None:
        """Öffnet einen Modus unter 'Battle Modes' und scrollt bei Bedarf."""
        self.open_from_overview(BATTLE_MODES, "Battle Modes")
        others = 0
        if tab:
            self.tap(self.need(tab, region=(0, 0.75, 1, 1), contains=True), wait=2.5)
        for _ in range(5):
            screen = self.look()
            hit = screen.find(*names)
            soon = screen.find("Coming Soon", contains=True)
            if hit:
                if soon and soon.y < hit.y:
                    raise NotAvailable(f"'{names[0]}' ist noch nicht freigeschaltet")
                if needed := self._needed_progress(screen, hit):
                    raise NotAvailable(f"'{names[0]}' ist noch gesperrt, nötig: {needed}")
                self.tap(hit, wait=3)
                return
            others += screen.find("AFK Stages", "AFK Stage", "Dura's Trials", "Arena") is not None
            self.device.swipe(540, 1200, 540, 700, 1500)
            self.sleep(2)
        self.save_debug("modus_fehlt")
        if others:  # die Liste war lesbar, der Modus steht nur nicht darin
            raise NotAvailable(
                f"'{names[0]}' fehlt unter 'Battle Modes', vermutlich noch nicht freigeschaltet"
            )
        raise BotError(f"'{names[0]}' nicht unter 'Battle Modes' gefunden.")

    @staticmethod
    def _needed_progress(screen: Screen, mode: Line) -> str | None:
        """Gesperrte Modi tragen über dem Namen "Reach AFK Progress" und darunter eine Zahl."""

        def above(line: Line) -> bool:
            return abs(line.x - mode.x) < 120 and 0 < mode.y - line.y < 200

        lock = next((ln for ln in screen.find_all("Reach AFK Progress", contains=True) if above(ln)), None)
        if lock is None:
            return None
        number = next((ln.text for ln in screen.lines if ln.text.isdigit() and above(ln)), "")
        return f"AFK Progress {number}".strip()

    # ---- Fehlersuche ----

    def save_once(self, name: str, screen: Screen | None = None) -> None:
        """Bild von einem Bildschirm, den wir noch kennenlernen wollen. Eines genügt, jedes weitere kostet Rechenzeit."""
        if not list(self.debug_dir.glob(f"*_{name}.png")):
            self.save_debug(name, screen)

    def save_debug(self, name: str, screen: Screen | None = None) -> Path:
        """Speichert Bild und erkannte Texte, damit sich Fehler nachvollziehen lassen."""
        if screen is None and self._seen is not None and self.clock() - self._seen_at < SAME_MOMENT:
            screen = self._seen
        if screen is None:
            image = self.device.screenshot()
            screen = Screen(image, self.reader(image))
        self.debug_dir.mkdir(parents=True, exist_ok=True)
        base = self.debug_dir / f"{datetime.now():%Y%m%d-%H%M%S-%f}_{name}"
        ok, png = cv2.imencode(".png", screen.image)
        if ok:
            base.with_suffix(".png").write_bytes(png.tobytes())
        text = "\n".join(f"{ln.x:5} {ln.y:5}  {ln.text}" for ln in screen.lines)
        base.with_suffix(".txt").write_text(text, encoding="utf-8")
        log.info("Bildschirmfoto gespeichert: %s", base.with_suffix(".png"))
        return base.with_suffix(".png")
