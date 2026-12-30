"""Ein kleines simuliertes AFK Journey: Bildschirme als Texte mit Position."""

from __future__ import annotations

import copy

import cv2
import numpy as np

from afkbot.bot import Bot
from afkbot.config import DEFAULTS
from afkbot.vision import Line

GREEN = (100, 160, 90)
CREAM = (240, 244, 248)

OVERVIEW = [
    ("AFK Progress", 97, 1859), ("Mystical", 310, 1877), ("Battle Modes", 463, 1890),
    ("Resonating", 614, 1878), ("Guild", 769, 1890), ("Homestead", 1012, 1669),
]  # fmt: skip


class FakeGame:
    """Tippen auf (x, y) löst die nächste passende Aktion des aktuellen Bildschirms aus."""

    def __setattr__(self, name, value):
        """Ändert ein Test das Spiel an der Bedienung vorbei, darf der Bot kein altes Bild benutzen."""
        super().__setattr__(name, value)
        if name in ("state", "popup"):
            for bot in self.__dict__.get("bots", ()):
                bot._seen = None

    def __init__(self) -> None:
        self.bots: list[Bot] = []
        self.screens: dict[str, dict] = {}
        self.state = "overview"
        self.popup: dict | None = None
        self.main_quest = True
        self.taps: list[tuple[str, int, int]] = []
        self.confirmed: list[str] = []
        self.now = 0.0
        self.running = True
        self.starts = 0
        self.add(
            "overview",
            OVERVIEW,
            {
                (460, 1830): "modes",
                (990, 1840): "menu",
                (90, 1830): "progress",
                (769, 1850): "guild",
            },
        )
        self.add(
            "menu",
            [(t, 300, 500 + 150 * i) for i, t in enumerate(("Friends", "Mail", "Quests", "Events"))],
            {(300, 500): "friends", (300, 650): "mail", (300, 800): "quests", (300, 950): "events"},
        )
        for name in ("modes", "friends", "mail", "quests", "events", "guild", "progress"):
            self.add(name, [(name.title() + " Titel", 540, 100)])

    def add(self, name, texts, actions=None, blobs=()):
        self.screens[name] = {"texts": list(texts), "actions": actions or {}, "blobs": blobs}

    def ask(self, text, then=None, icon=False, faint=""):
        self.popup = {"text": text, "then": then, "icon": icon, "faint": faint}

    # ---- Schnittstelle von Device ----

    def screenshot(self):
        image = np.zeros((1920, 1080, 3), np.uint8)
        if self.popup:
            image[640:1330] = CREAM
            if self.popup["icon"]:
                cv2.circle(image, (700, 950), 14, (255, 170, 190), -1)
            cv2.circle(image, (634, 1305), 82, CREAM, -1)
            cv2.circle(image, (864, 1305), 82, GREEN, -1)
        else:
            for x, y in self.screens[self.state]["blobs"]:
                image[y - 50 : y + 50, x - 50 : x + 50] = GREEN
            if self.state == "overview" and self.main_quest:
                cv2.circle(image, (778, 1400), 14, (30, 150, 255), -1)  # orange Raute über "Track"
        return image

    def read(self, _image):
        if self.popup:
            lines = [Line(self.popup["text"], 550, 950, 200)] if self.popup["text"] else []
            return lines + ([Line(self.popup["faint"], 550, 1000, 200, 0.4)] if self.popup["faint"] else [])
        texts = self.screens[self.state]["texts"]
        return [Line(t, x, y, x - 50) for t, x, y in (texts() if callable(texts) else texts)]

    def tap(self, x, y):
        if self.popup:
            popup = self.popup
            if abs(y - 1305) < 90 and abs(x - 864) < 90:
                self.popup = None
                self.confirmed.append(popup["text"])
                if popup["then"]:
                    popup["then"]()
            elif abs(y - 1305) < 90 and abs(x - 634) < 90:
                self.popup = None
            return
        self.taps.append((self.state, x, y))
        for (ax, ay), action in self.screens[self.state]["actions"].items():
            if abs(ax - x) < 60 and abs(ay - y) < 60:
                if callable(action):
                    action()
                else:
                    self.state = action
                return

    def back(self):
        if self.popup:
            self.popup = None
        elif self.state == "overview":
            self.ask("Are you sure you want to exit the game?")
        else:
            self.state = "overview"

    def swipe(self, *_args):
        pass

    def game_running(self):
        return self.running

    def start_game(self):
        self.starts += 1
        self.running = True

    def stop_game(self):
        self.running = False
        self.state = "overview"
        self.popup = None

    def bot(self, tmp_path, **sections) -> Bot:
        config = copy.deepcopy(DEFAULTS)
        for section, values in sections.items():
            config[section].update(values)

        def sleep(seconds):
            self.now += seconds

        def clock():
            self.now += 0.01
            return self.now

        bot = Bot(self, self.read, config, tmp_path / "debug", sleep, clock)
        self.bots.append(bot)
        return bot
