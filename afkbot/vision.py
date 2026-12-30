"""Erkennt Texte und Popups auf einem Bildschirmfoto (1080 x 1920)."""

from __future__ import annotations

import hashlib
import logging
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from difflib import SequenceMatcher

import cv2
import numpy as np

WIDTH, HEIGHT = 1080, 1920
MIN_SCORE = 0.6  # ab hier gilt eine Zeile als sicher gelesen
FAINT_SCORE = 0.25  # darunter ist es Rauschen
# So hoch ist das verkleinerte Bild, auf dem die Texterkennung Zeilen sucht. Gemessen am 30.12.2026 an 73 echten
# Bildern: 1,6 statt 2,9 Sekunden. Bei 1280 verschmolzen "51K/610" und "7556/1380", bei 960 fehlte noch mehr.
SEARCH_SIZE = 1408
CHANGED = 12  # so viel anders muss ein Farbwert sein, damit er zählt
BAND_EDGE, MAX_CHANGED = 50, 0.6
MAX_KNOWN = 3000  # so viele gelesene Zeilen merkt er sich höchstens

# Suchbereiche als Anteile: links, oben, rechts, unten
FULL = (0.0, 0.0, 1.0, 1.0)
LOWER = (0.0, 0.4, 1.0, 1.0)
BOTTOM = (0.0, 0.8, 1.0, 1.0)

Region = tuple[float, float, float, float]

BAR = (0.0, 0.93, 1.0, 1.0)
BAR_LEFT = (0.0, 0.93, 0.2, 1.0)
# Einträge im Menü unten rechts. Neue Konten sehen nur einen Teil davon.
MENU_ENTRIES = (
    "Friends", "Mail", "Quests", "Events", "Noble Path",
    "Trolley", "Inventory", "Guide", "Emporium",
)  # fmt: skip


# Unter "skip this part of the story line?" steht die Zusammenfassung in Altrosa (HSV 171, 46, 150). Das
# liegt knapp über der Grenze für ein Symbol, der Bot übersprang deshalb nichts (Fynkenflug, 28.12.2026).
SUMMARY_COLOR = (167, 0, 140), (175, 52, 160)
# Farbige Zeilen in der Frage der Sanduhr: orange die Versuche, blass rot die Zeit bis zu den nächsten.
ATTEMPTS = re.compile(
    r"Remaining attempts\s*:?\s*\d{1,2}|Free attempts?\s*\+\s*\d\s*in\s*\d{1,2}:\d{2}:\d{2}", re.I
)


@dataclass(frozen=True)
class Line:
    """Eine erkannte Textzeile. x und y sind ihr Mittelpunkt."""

    text: str
    x: int
    y: int
    left: int = 0
    score: float = 1.0

    @property
    def key(self) -> str:
        return normalize(self.text)


Reader = Callable[[np.ndarray], list[Line]]


def normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9/]", "", text.lower())


def matches(text: str, wanted: str, contains: bool = False) -> bool:
    """Vergleicht ganze Zeilen und verzeiht bei längeren Wörtern kleine Lesefehler."""
    a, b = normalize(text), normalize(wanted)
    if a == b or (contains and b in a):
        return True
    return len(b) >= 6 and SequenceMatcher(None, a, b).ratio() >= 0.87


class _KnownTexts:
    """Merkt sich gelesene Textzeilen. Steht dieselbe Zeile Punkt für Punkt gleich wieder da, liest er sie nicht neu.

    Auf der Heldenseite und in der Halle ändern sich von Blick zu Blick meist nur ein paar Zahlen.
    """

    def __init__(self, recognizer) -> None:
        self.recognizer = recognizer
        self.known: dict[tuple, tuple[str, float]] = {}

    def __call__(self, args):
        from rapidocr.ch_ppocr_rec.typings import TextRecOutput

        images = [args.img] if isinstance(args.img, np.ndarray) else list(args.img)
        keys = [(image.shape, hashlib.sha256(image.tobytes()).digest()) for image in images]
        new = {key: image for key, image in zip(keys, images, strict=True) if key not in self.known}
        if len(self.known) + len(new) > MAX_KNOWN:
            self.known.clear()
            new = dict(zip(keys, images, strict=True))
        if new:
            result = self.recognizer(replace(args, img=list(new.values())))
            self.known.update(zip(new, zip(result.txts, result.scores, strict=True), strict=True))
        texts, scores = zip(*(self.known[key] for key in keys), strict=True)
        return TextRecOutput(images, texts, scores, [None] * len(images), 0.0)


@dataclass(frozen=True)
class Found:
    """Eine gelesene Zeile mit dem oberen und unteren Rand ihres Kastens."""

    line: Line
    top: int
    bottom: int

    def lower(self, by: int) -> Found:
        return Found(replace(self.line, y=self.line.y + by), self.top + by, self.bottom + by)


def changed_bands(before: np.ndarray, after: np.ndarray, found: list[Found]) -> list[tuple[int, int]]:
    """Waagerechte Streifen, in denen sich etwas geändert hat. Sie schneiden keine schon gelesene Zeile durch.

    Die Suche nach Text kostet auf jedem Bild gleich viel, auch wenn nur ein Knopf neu ist. Ist mehr als etwa die
    Hälfte anders, kommt das ganze Bild dran.
    """
    rows = np.flatnonzero((cv2.absdiff(before, after) > CHANGED).any(axis=(1, 2)))
    if not rows.size:
        return []
    bands = []
    for part in np.split(rows, np.flatnonzero(np.diff(rows) > 2 * BAND_EDGE) + 1):
        top, bottom = int(part[0]) - BAND_EDGE, int(part[-1]) + BAND_EDGE
        for _ in range(3):
            cut = [f for f in found if f.top < bottom + 8 and f.bottom > top - 8]
            top = min([top, *(f.top - 9 for f in cut)])
            bottom = max([bottom, *(f.bottom + 9 for f in cut)])
        top, bottom = max(0, top), min(HEIGHT, bottom)
        if bands and top <= bands[-1][1]:
            bands[-1] = bands[-1][0], max(bottom, bands[-1][1])
        else:
            bands.append((top, bottom))
    if sum(b - a for a, b in bands) > MAX_CHANGED * HEIGHT:
        return [(0, HEIGHT)]
    return bands


def _calm_engine(threads: int):
    """Texterkennung mit wenigen Kernen, die in den Pausen nicht weiter rechnen.

    Von sich aus nimmt onnxruntime alle Kerne und lässt sie nach jedem Bild noch in einer Schleife warten.
    """
    from rapidocr import RapidOCR
    from rapidocr.inference_engine.onnxruntime.main import OrtInferSession

    plain = OrtInferSession._init_sess_opts

    def options(cfg):
        chosen = plain(cfg)
        chosen.intra_op_num_threads = threads
        chosen.add_session_config_entry("session.intra_op.allow_spinning", "0")
        return chosen

    OrtInferSession._init_sess_opts = staticmethod(options)
    try:
        engine = RapidOCR(params={"Global.log_level": "error"})
        # Die Modelle lädt RapidOCR erst, wenn sie gebraucht werden. Hier gelten noch die Optionen von oben.
        engine._load_det_model()
        engine.text_rec = _KnownTexts(engine._load_rec_model())
        return engine
    finally:
        OrtInferSession._init_sess_opts = staticmethod(plain)


def threads_for(cores: int) -> int:
    """0 heißt: die Hälfte der Kerne, höchstens zwei. Bei vier war der Lüfter sehr laut (Fynkenflug, 30.12.2026)."""
    return cores if cores > 0 else min(2, max(1, (os.cpu_count() or 2) // 2))


def make_ocr_reader(cores: int = 0) -> Reader:
    logging.getLogger("RapidOCR").setLevel(logging.ERROR)
    threads = threads_for(cores)
    cv2.setNumThreads(threads)
    engine = _calm_engine(threads)
    small = engine.text_det.limit_type, engine.text_det.limit_side_len
    last: tuple[np.ndarray, list[Found]] | None = None

    def read(image: np.ndarray) -> list[Line]:
        """Ganze Bildschirme sucht er verkleinert nach Text ab, das spart fast die halbe Rechenzeit. Gelesen wird in voller
        Größe. Ausschnitte bleiben, wie sie sind. Hat sich nur ein Teil des Bildes geändert, sucht er nur dort.
        """
        nonlocal last
        if image.shape[:2] != (HEIGHT, WIDTH):
            engine.text_det.limit_type, engine.text_det.limit_side_len = small
            return [found.line for found in recognize(image)]
        bands = [(0, HEIGHT)] if last is None else changed_bands(last[0], image, last[1])
        found = [] if last is None else [f for f in last[1] if not any(a <= f.line.y < b for a, b in bands)]
        for top, bottom in bands:
            part = image[top:bottom]
            engine.text_det.limit_type = "max"
            engine.text_det.limit_side_len = round(max(part.shape[:2]) * SEARCH_SIZE / HEIGHT)
            found += [f.lower(top) for f in recognize(part)]
        if bands:
            last = image.copy(), sorted(found, key=lambda f: f.top)
        return [f.line for f in last[1]]

    def recognize(image: np.ndarray) -> list[Found]:
        result = engine(image, use_cls=False)
        if result.boxes is None or not result.txts:
            return []
        lines = []
        for box, text, score in zip(result.boxes, result.txts, result.scores, strict=True):
            if score >= FAINT_SCORE:
                cx, cy = np.mean(box, axis=0)
                line = Line(text.strip(), int(cx), int(cy), int(min(p[0] for p in box)), float(score))
                lines.append(Found(line, int(min(p[1] for p in box)), int(max(p[1] for p in box))))
        return lines

    return read


def green_blobs(image: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Grüne Knöpfe als (Mitte x, Mitte y, Breite, Höhe)."""
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (45, 70, 110), (75, 255, 255))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    blobs = []
    for i in range(1, count):
        x, y, w, h, area = (int(v) for v in stats[i])
        if w >= 60 and h >= 60 and area > 0.55 * w * h:
            blobs.append((x + w // 2, y + h // 2, w, h))
    return blobs


@dataclass(frozen=True)
class Popup:
    """Hinweisfenster mit Bestätigen (grüner Haken oder 'Confirm') und evtl. Abbrechen."""

    text: str
    confirm: tuple[int, int]
    cancel: tuple[int, int] | None
    checkbox: tuple[int, int] | None = None
    faint: bool = False  # ein Teil des Textes war nicht sicher lesbar
    icon: bool = False  # ein farbiges Symbol steht im Text, z. B. ein Diamant


@dataclass
class Screen:
    image: np.ndarray
    lines: list[Line] = field(default_factory=list)

    def __post_init__(self) -> None:
        # Unsichere Zeilen zählen nirgends als Treffer, machen ein Popup aber verdächtig.
        self.faint = [ln for ln in self.lines if ln.score < MIN_SCORE]
        self.lines = [ln for ln in self.lines if ln.score >= MIN_SCORE]

    def find_all(self, *wanted: str, region: Region = FULL, contains: bool = False) -> list[Line]:
        left, top, right, bottom = region
        return [
            line
            for line in self.lines
            if left * WIDTH <= line.x <= right * WIDTH
            and top * HEIGHT <= line.y <= bottom * HEIGHT
            and any(matches(line.text, w, contains) for w in wanted)
        ]

    def find(self, *wanted: str, region: Region = FULL, contains: bool = False) -> Line | None:
        """Erster Treffer; die Reihenfolge der gesuchten Texte ist die Rangfolge."""
        for w in wanted:
            if hits := self.find_all(w, region=region, contains=contains):
                return hits[0]
        return None

    def is_overview(self) -> bool:
        """Hauptansicht mit der Menüleiste am unteren Rand."""
        if self.menu_open():
            return False  # die Leiste kann hinter dem Menü sichtbar bleiben
        # Auch "Battle Modes" zeigt die Leiste, dort steht links aber ein Pfeil statt "AFK".
        # Neue Konten zeigen nur "AFK" statt "AFK Progress". Läuft Auto Battle im Hintergrund,
        # heißt der Knopf "Auto Progress" und ist rechts abgeschnitten (echtes Spiel, 22.12.2026).
        labels = ("AFK", "Auto", "Progr")
        if not any(self.find(label, region=BAR_LEFT, contains=True) for label in labels):
            return False
        return self.has_bar()

    def has_bar(self) -> bool:
        """Die Menüleiste ist zu sehen, in der Hauptansicht oder unter "Battle Modes"."""
        others = ("Mystical", "Resonating", "Guild")
        found = any(self.find(o, region=BAR, contains=True) for o in others)
        return found and self.find("Battle Modes", region=BAR) is not None

    def menu_open(self) -> bool:
        return sum(self.find(entry) is not None for entry in MENU_ENTRIES) >= 3

    def account_page(self) -> bool:
        """Kontoseite des Spiels mit "Log Out" und "Delete Account". Dort darf der Bot nichts antippen."""
        entries = ("User Center", "Switch Accounts", "Log Out", "Delete Account")
        return sum(self.find(entry) is not None for entry in entries) >= 2

    def popup(self) -> Popup | None:
        return self._icon_popup() or self._text_popup()

    def _message(self, bottom: int) -> str:
        return " ".join(ln.text for ln in self.lines if 0.3 * HEIGHT < ln.y < bottom)

    def _doubts(self, bottom: int) -> dict[str, bool]:
        """Hinweise auf einen versteckten Preis über dem Knopf."""
        top = 0.3 * HEIGHT
        # "Don't remind" steht über der Frage neben der bunten Figur, dort ist kein Preis.
        question = [
            ln
            for ln in self.lines
            if top < ln.y < bottom and not matches(ln.text, "Don't remind", contains=True)
        ]
        rows = [ln.y for ln in question]
        faint = not rows or any(top < ln.y < bottom for ln in self.faint)
        if not rows:
            return {"faint": True, "icon": False}
        # Der Text ist dunkel auf hell. Kräftige Farben dazwischen sind ein Symbol.
        band = self.image[max(0, min(rows) - 35) : max(rows) + 35, 150:930]
        hsv = cv2.cvtColor(band, cv2.COLOR_BGR2HSV)
        saturation = hsv[:, :, 1]
        saturation[cv2.inRange(hsv, *SUMMARY_COLOR) > 0] = 0
        for ln in question:
            # Diese Zeilen sind im Spiel farbig. Ausgenommen ist nur ihr eigener Text, ein Symbol
            # daneben oder in einer anderen Zeile zählt weiter.
            if ATTEMPTS.fullmatch(ln.text.strip()) and ln.left > 150:
                y, left, right = ln.y - max(0, min(rows) - 35), ln.left - 150, 2 * ln.x - ln.left - 150
                saturation[max(0, y - 30) : y + 30, max(0, left - 6) : right + 6] = 0
        return {"faint": faint, "icon": int((saturation > 45).sum()) > 120}

    def _icon_popup(self) -> Popup | None:
        # Eine Rückfrage hat genau einen grünen Knopf. Stehen mehrere nebeneinander, ist es eine
        # Auswahl wie "Select Opponent" in der Arena, dort startet jeder Knopf einen Kampf.
        arena = self.find("Select Opponent", contains=True)
        blobs = [b for b in green_blobs(self.image) if 110 <= b[2] <= 210 and 0.8 <= b[2] / b[3] <= 1.25]
        for x, y, _, h in blobs:
            if any(abs(other[1] - y) < 80 and abs(other[0] - x) > 100 for other in blobs):
                continue
            if arena and abs(x - 864) > 20:  # echte Rückfragen: 864 oder 865, der Gegner rechts: 903
                continue
            if not (x > 0.45 * WIDTH and 0.4 * HEIGHT < y < 0.9 * HEIGHT):
                continue
            # Über dem Haken liegt eine helle, fast farblose Fläche. Das
            # unterscheidet Popups von anderen grünen Symbolen.
            panel = self.image[max(0, y - 220) : y - 130, 200:880]
            if panel.size == 0 or np.median(panel.min(axis=2)) < 200:
                continue
            remind = self.find("Don't remind", region=(0, 0.1, 0.6, 0.6), contains=True)
            return Popup(
                text=self._message(y - h // 2),
                confirm=(x, y),
                cancel=(x - 230, y) if self._is_light(x - 230, y) else None,
                checkbox=(remind.left - 34, remind.y) if remind else None,
                **self._doubts(y - h // 2),
            )
        return None

    def _is_light(self, x: int, y: int) -> bool:
        if x < 60:
            return False
        ring = self.image[y - 60 : y + 60, x - 60 : x + 60]
        return bool(np.median(ring.min(axis=2)) > 200)

    def _text_popup(self) -> Popup | None:
        confirm = self.find("Confirm", region=LOWER)
        if confirm is None:
            return None
        cancel = self.find("Cancel", "Next Time", region=LOWER)
        return Popup(
            text=self._message(confirm.y - 40),
            confirm=(confirm.x, confirm.y),
            cancel=(cancel.x, cancel.y) if cancel else None,
            **self._doubts(confirm.y - 40),
        )
