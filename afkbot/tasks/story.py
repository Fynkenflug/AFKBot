"""Story weiterspielen: zum Ziel laufen, Gespräche überspringen, Kämpfe bestreiten.

Rätsel löst der Bot nur, wenn man einen Gegenstand einsetzen oder einen Knopf halten muss. Spricht er eine Figur an, wählt er zuerst die verfolgte Quest, sonst der
Reihe nach die anderen Knöpfe. Den letzten zum Gehen nimmt er erst, wenn alles andere gesagt ist. Geht es nicht weiter oder kommt ein
unbekannter Bildschirm, speichert er ein Bild, meldet sich und lässt das Spiel so stehen.
Alle Texte und Positionen stammen aus dem echten Spiel vom 23.12.2026.
"""

from __future__ import annotations

import logging
import re

import cv2
import numpy as np

from ..bot import NETWORK_POPUPS, PRICE, Bot, PopupResult, bar_gone
from ..errors import BotError, NotAvailable
from ..guide.modes import STAGES
from ..invest import TEAM_SIZE
from ..vision import Line, Popup, Screen, matches
from . import journal, lineup, speed, stages
from .journal import TELEPORT_QUESTION

log = logging.getLogger("afkbot")

Way = tuple[int, int]  # Richtung und Entfernung, gesehen von der Figur
CALL_FOR_HELP = "Bitte hier selbst weiterspielen"
TRACK = (778, 1400)
TRACK_AREA = (0.6, 0.7, 0.85, 0.82)
USE = (540, 1226)  # großer runder Knopf zum Reden, Öffnen oder Kämpfen
JOYSTICK = (540, 1487)
PLAYER = (540, 915)  # die eigene Figur steht immer in der Mitte
MAX_APPROACHES = 6
SKIP_AREA = (0.8, 0.9, 1.0, 1.0)
BATTLE_AREA = (0.35, 0.9, 1.0, 0.96)
USE_LABEL = (0.35, 0.665, 0.65, 0.7)
SKIP_QUESTION = "Are you sure you want to skip this part of the story line"
INCOMPLETE = "Your formation is incomplete"
REMIND = re.compile(r"^Don't remind for \d+ days\s*", re.I)
# Knöpfe, hinter denen ein Laden stecken könnte
TRADE = re.compile(r"shop|store|trade|\bbuy|purchas|\bpay|\bsell|donat|exchange|diamond|\bgold\b", re.I)
MAX_CHESTS = 5  # Truhen an einer Stelle
WORLD = (slice(260, 1100), slice(150, 930))
MOVING = 10  # Änderung des Bildes: beim Laufen 46, im Stehen 3
# Hier zeigt das Spiel Gegenstände, die man für die Quest einsetzen muss.
ITEMS = [(391, 1225), (535, 1225), (678, 1225)]
WAITING = "Das Gebiet öffnet erst in"  # daran erkennt play.py, dass Warten nötig ist
MAX_ITEMS = 9
# "TAP & HOLD" steht im Bogen über einem goldenen Knopf an der Stelle von USE (25.12.2026).
HOLD_LABEL = (0.35, 0.55, 0.65, 0.63)
HOLD_TIMES = (4000, 7000, 10000)  # Millisekunden, jeder Versuch etwas länger
# Findet "Track" nichts, sieht sich der Bot in alle vier Richtungen um.
AROUND = [(0, -130), (130, 0), (0, 130), (-130, 0)]
# Rätsel, die der Bot nicht selbst löst. Quelle: afk-journey.fandom.com/wiki/Golden_Banquet
SOLUTIONS = {
    "trap door": "Die drei Hebel ziehen, bis an der Wand oben der Kopf, in der Mitte die Hand und "
    "unten das Schwert zu sehen ist",
}
MAX_WALK = 90
MARKER_SECONDS = (
    300  # so lange versucht er je Aufgabe, zu roten Rauten zu kommen, dann macht er etwas anderes
)
GROUND = (slice(300, 1400), slice(150, 930))  # Boden um die Figur, ohne Knöpfe
FIGURE = (slice(480, 720), slice(300, 500))  # die Figur darin, sie bleibt immer an derselben Stelle
SURE_SHIFT, FAR_SHIFT = 0.08, 340  # ab dann ist der Vergleich zweier Bilder sicher, und so weit reicht er
PIECE = 900  # Millisekunden: Längere Wege läuft er in Stücken, damit er nach jedem sieht, wie weit er kam
MAX_MARKER_TRIES, MARKER_STEPS = 9, 40  # Versuche je Aufgabe und Schritte je roter Raute
MARKER_ABOVE = 100  # so weit schwebt die Raute über dem Gegenstand
LOOK_EVERY = 6  # so oft liest er unterwegs den ganzen Bildschirm
MAX_FIGHT = 150
MAX_IDLE = 3  # so oft hintereinander "Track" ohne jede Wirkung
MAX_EVENTS = 8  # so viele Ereignisse, ohne dass sich der Text der Quest ändert
MAX_UNKNOWN = 12


class Stuck(Exception):
    """Hier muss ein Mensch weiterspielen."""


class Story:
    def __init__(self, bot: Bot) -> None:
        self.bot = bot
        self.quest: tuple[str, ...] = ()
        self.said: set[str] = set()  # schon gewählte Knöpfe bei Figuren
        self.talked_out = False  # bei der Figur hier ist alles gesagt
        self.idle = self.events = self.unknown = self.approaches = self.items = self.holds = 0
        self.searched = False
        self.end = 0.0
        self.fighting = False
        self.stages_for = 0  # für diese AFK Stage hat der Bot schon gekämpft
        self.fights = self.skips = self.steps = self.chests = self.chests_here = 0
        self.marker_tries = self.marker_skip = 0  # rote Rauten in der Spielwelt
        self.marker_start = 0.0
        self.trail: list[tuple[Way, int]] = []  # Schritte, seit er sie zuerst sah

    def play(self, end: float, max_fights: int) -> str:
        self.end = end
        while self.bot.clock() < self.end:
            screen = self.bot.look()
            if self._talk(screen) or self._battle(screen, max_fights):
                self.unknown = 0
            elif screen.is_overview():
                self.unknown = 0
                self._world(screen)
            else:
                self._wait_unknown(screen)
        return "Zeit ist um"

    # ---- Gespräche und Fenster ----

    def _talk(self, screen: Screen) -> bool:
        bot = self.bot
        if popup := screen.popup():
            self._answer(screen, popup)
            return True
        if bot.turn_guide_card(screen):  # an "Explosive Barrel" (2/5) gab er am 29.12.2026 auf
            return True
        if entry := _quest_entry(screen, self.quest):
            bot.tap(entry, wait=3)
            self._event(f"Quest bei der Figur gewählt: {entry.text}")
            return True
        if skip := screen.find("Skip", region=SKIP_AREA):
            bot.tap(skip, wait=2)
            return True
        if not screen.is_overview() and (close := screen.find("Tap to", contains=True)):
            if self.fighting and screen.find("Victory", contains=True):
                self.fighting = False
                self.fights += 1
                self._event("Kampf gewonnen")
            bot.tap(close, wait=3)
            return True
        return self._choose(screen)

    def _choose(self, screen: Screen) -> bool:
        """Wählt bei einer Figur den nächsten Knopf, der noch nicht dran war, und nie einen Laden."""
        options, way_out = choices(screen)
        if not options and way_out is None:
            return False
        new = [ln for ln in options if ln.text not in self.said and not TRADE.search(ln.text)]
        if new:
            self.said.add(new[0].text)
            self.bot.tap(new[0], wait=3)
            self._event(f"Im Gespräch gewählt: {new[0].text}")
        elif way_out:
            self.talked_out = True
            self.bot.tap(way_out, wait=3)
            self._event(f"Alles gesagt, gehe weiter: {way_out.text}")
        else:
            raise Stuck("In diesem Gespräch führt kein Knopf weiter")
        return True

    def _answer(self, screen: Screen, popup: Popup) -> None:
        bot = self.bot
        # Unter der Frage steht eine Zusammenfassung der Story. Darin dürfen Zahlen und Wörter wie
        # "gold" vorkommen, deshalb zählt nur die Frage selbst. Ein Symbol wäre ein Preis.
        question = REMIND.sub("", popup.text).split("?")[0]
        free = not popup.icon and not PRICE.search(popup.text)
        if INCOMPLETE.lower() in popup.text.lower():
            # Anderswo wird das bestätigt, in der Story ging so ein Kampf verloren (23.12.2026).
            if popup.cancel:
                bot.tap(popup.cancel)
            raise Stuck("Im Team ist noch Platz, bitte Helden aufstellen")
        if free and matches(question, SKIP_QUESTION):
            bot.tap(popup.confirm, wait=3)
            self.skips += 1
            self._event("Gespräch übersprungen")
        elif free and matches(question, TELEPORT_QUESTION) and popup.text.rstrip().endswith("?"):
            bot.tap(popup.confirm, wait=8)
            self._event("Zum nächsten Wegstein teleportiert")
        elif bot.handle_popup(screen, NETWORK_POPUPS) is PopupResult.COSTS:
            raise Stuck("Das Spiel fragt nach einer Ausgabe")
        else:
            self._event("Rückfrage beantwortet")

    # ---- Kämpfe ----

    def _battle(self, screen: Screen, max_fights: int) -> bool:
        if screen.is_overview():
            return False
        if stages.in_battle(screen):
            speed.watch(self.bot, screen, 4)
            return True
        if stages.is_defeat(screen):
            raise Stuck("Kampf verloren, erst die Helden stärken")
        button = screen.find("Battle", region=BATTLE_AREA)
        # "Auto Battle" gehört zu den AFK Stages, dort ist der Bot dann falsch.
        if button is None or screen.find("Auto Battle") or len(screen.find_all("Lvl", contains=True)) < 3:
            return False
        if self.fights >= max_fights:
            raise Stuck(f"Obergrenze von {max_fights} Kämpfen erreicht")
        need_full_team(self.bot, screen)
        log.info("Kampf in der Story")
        self.fighting = True
        self.bot.tap(button, wait=5)
        self._event("Kampf gestartet")
        # Den Kampf selbst muss der Bot nicht erkennen, nur sein Ende.
        self.bot.wait_until(fight_over, timeout=MAX_FIGHT)
        return True

    # ---- Spielwelt ----

    def _world(self, screen: Screen) -> None:
        self._read_quest(screen)
        if screen.find("Unlock Conditions"):
            self._unlock_area(screen)
            return
        if screen.find("Track", region=TRACK_AREA) is None:
            # Beim Klettern oder gleich nach einem Gespräch ist er kurz ausgeblendet (25.12.2026).
            if not self.bot.wait_until(_ready, timeout=12):
                raise Stuck("Der Knopf 'Track' ist nicht zu sehen")
            return
        if self._hold(screen):
            return
        if self._open_chest(screen) or (self._use_item(screen) and not self.bot.look().is_overview()):
            return
        self.bot.tap_point(TRACK, "Track", wait=2)
        if self._walk():
            self.idle = self.chests_here = self.approaches = 0
            self.trail.clear()
            self.talked_out = False
        self._at_goal(self.bot.look())

    def _at_goal(self, after: Screen) -> None:
        """Die Figur steht wieder. Entweder ist hier etwas zu tun, oder "Track" hat nichts gebracht."""
        if not after.is_overview() or self._hold(after):
            return
        if not usable(after) and self._approach_enemy(after):
            return
        if usable(after) and not self.talked_out:
            self.bot.tap_point(USE, "Track", wait=3)
            self._event("Knopf am Ziel benutzt")
            if not self.bot.look().is_overview():
                self.idle = 0
                return
        if self._go_to_marker(after):
            return
        self.idle += 1
        if self.idle >= MAX_IDLE and not self._search_around():
            raise Stuck(f"'Track' bringt uns nicht weiter, vielleicht ein Rätsel{solution(self.quest)}")

    def _go_to_marker(self, screen: Screen) -> bool:
        """Läuft zu einer roten Raute und benutzt, was dort steht.

        Bei "Search For Clues" endet "Track" mitten im Gebiet. Wo die Hinweise liegen, zeigen nur die
        Rauten (MarmeladenSoos, 28.12.2026).
        """
        found = quest_markers(screen)
        if found and self.marker_tries == 0:
            self.marker_start = self.bot.clock()
        if self.marker_tries and self.bot.clock() - self.marker_start > MARKER_SECONDS:
            raise Stuck("Ich komme nicht zu den roten Rauten, etwas steht im Weg")
        if self.marker_tries >= MAX_MARKER_TRIES or not (found or self.trail):
            return False
        self.marker_tries += 1
        if not found:
            self._go_back()
            return True
        log.info("%d rote Rauten zu sehen, laufe zu einer davon.", len(found))
        # Kam er bei der nächsten nicht an, ist die danach dran.
        way = sorted(map(_way, found), key=lambda w: np.hypot(*w))[self.marker_skip % len(found)]
        if self._walk_around(way):
            self.idle = self.marker_skip = 0
        elif self.bot.look().is_overview():
            self.marker_skip += 1
        return True

    def _walk_around(self, way: Way) -> bool:
        """Läuft zu einer Stelle und um Hindernisse herum (Route). True: Dort war etwas zu benutzen."""
        route = Route(way, side=1 if self.marker_tries % 2 else -1)
        bar = self.bot.glance()
        for number in range(1, MARKER_STEPS + 1):
            if self.bot.clock() - self.marker_start > MARKER_SECONDS or (step := route.next()) is None:
                break
            shift = self._walk_on(*step, route.pace)
            screen = self.bot.glance()
            # Lesen dauert lange. Das tut er nur, wenn sich etwas getan hat, und sonst ab und zu.
            if bar_gone(bar, screen) or usable(screen) or golden(screen) or number % LOOK_EVERY == 0:
                screen = self.bot.look()
                if not screen.is_overview() or self._hold(screen):
                    return False
                if usable(screen):
                    self.bot.tap_point(USE, "Track", wait=3)
                    self._event("Knopf bei einer roten Raute benutzt")
                    return True
            markers = [_way(marker) for marker in quest_markers(screen)]
            route.update(shift, markers)
        log.info("Bei dieser Raute kam ich nicht an. %s", route.trace())
        self.bot.save_debug("story_hindernis")
        return False

    def _walk_on(self, way: Way, duration: int, pace: float) -> np.ndarray:
        """Läuft in Stücken und zählt zusammen, wie weit er kam. Steht er an etwas an, hört er früher auf."""
        total = np.zeros(2)
        before = self.bot.glance()
        while duration > 0:
            piece = duration if duration < PIECE + 300 else PIECE
            duration -= piece
            self._push(way, piece)
            screen = self.bot.glance()
            if change(before, screen) <= MOVING:
                break
            self.trail.append((way, piece))
            shift = walked(before, screen, way)
            total += _unit(way) * pace * piece if shift is None else shift
            if shift is not None and np.hypot(*shift) < 0.15 * pace * piece:
                break
            if usable(screen) or bar_gone(before, screen):
                break
            before = screen
        return total

    def _go_back(self) -> None:
        """Beim Laufen zur einen Raute sind die anderen aus dem Bild gerutscht: denselben Weg zurück."""
        log.info("Keine Raute mehr im Bild, gehe zurück.")
        for (dx, dy), duration in reversed(self.trail):
            self._push((-dx, -dy), duration)
            if quest_markers(self.bot.glance()):
                break
        self.trail.clear()

    def _push(self, way: Way, duration: int) -> None:
        length = max(float(np.hypot(*way)), 1.0)
        x, y = JOYSTICK
        goal = int(x + 130 * way[0] / length), int(y + 130 * way[1] / length)
        self.bot.device.swipe(x, y, *goal, duration)
        self.bot.sleep(0.7)

    def _hold(self, screen: Screen) -> bool:
        """Hält den goldenen Knopf gedrückt, wenn "TAP & HOLD" darüber steht."""
        if self.holds >= len(HOLD_TIMES) or not must_hold(screen) or self.bot.price_near(screen, USE):
            return False
        duration = HOLD_TIMES[self.holds]
        self.holds += 1
        self._event(f"Halte den Knopf {duration // 1000} Sekunden gedrückt")
        self.bot.device.swipe(*USE, *USE, duration)
        self.bot.sleep(2)
        if must_hold(self.bot.look()):
            self.bot.save_debug("story_halten")
        else:
            # Es können mehrere sein, etwa verdorbene Pflanzen in "Whispering Woods".
            self.idle = self.holds = 0
        return True

    def _search_around(self) -> bool:
        """Geht einmal je Aufgabe ein Stück in jede Richtung und benutzt, was dabei auftaucht."""
        if self.searched:
            return False
        self.searched = True
        log.info("'Track' bringt uns nicht weiter, sehe mich um.")
        x, y = JOYSTICK
        for dx, dy in AROUND:
            self.bot.device.swipe(x, y, x + dx, y + dy, 1200)
            self.bot.sleep(1)
            screen = self.bot.look()
            if not screen.is_overview() or self._hold(screen):
                return True
            if usable(screen):
                self.bot.tap_point(USE, "Track", wait=3)
                self._event("Beim Umsehen einen Knopf gefunden")
                return True
        return True  # von hier aus "Track" noch einmal versuchen

    def _unlock_area(self, screen: Screen) -> None:
        """Das nächste Gebiet ist gesperrt. Fehlen dafür AFK Stages, kämpft der Bot sie frei."""
        needed, hours = missing_stage(screen), unlock_time(screen)
        wait = f". {WAITING} {hours}" if hours else ""
        if needed is None:
            raise Stuck(f"Das nächste Gebiet ist noch gesperrt{wait}")
        have, goal = needed
        if self.stages_for == goal or not self.bot.config["story"]["stages_freispielen"]:
            raise Stuck(f"Für das nächste Gebiet fehlt AFK Stage {goal}, geschafft ist {have}{wait}")
        self.stages_for = goal
        self.bot.note(f"Für das nächste Gebiet fehlt AFK Stage {goal}, spiele ab Stage {have + 1}")
        start = self.bot.clock()
        try:
            stages.open_afk_formation(self.bot)
            need_full_team(self.bot, self.bot.look())
            lineup.prepare(self.bot, STAGES)  # nach Niederlagen steht noch das zuletzt probierte Team
            stages.push(self.bot, "AFK Stages", goal=goal - have)
        except BotError as error:
            raise Stuck(f"AFK Stages gingen nicht: {error}") from error
        self.bot.goto_overview()
        self.end += self.bot.clock() - start  # die Zeit gehört nicht zur Story
        self.idle = self.events = 0

    def _use_item(self, screen: Screen) -> bool:
        """Setzt einen Gegenstand der Quest ein, zum Beispiel einen Zweig. Danach geht es mit "Track" weiter."""
        cards = quest_items(screen)
        if not cards or self.items >= MAX_ITEMS:
            return False
        # Hilft der erste nicht, kommt beim nächsten Mal der daneben dran.
        card = cards[self.items % len(cards)]
        self.items += 1
        if self.items == 1:
            self.bot.save_debug("story_gegenstand", screen)
        log.info("Setze einen Gegenstand der Quest ein.")
        self.bot.tap_point(card, "Track", wait=3)
        return True

    def _approach_enemy(self, screen: Screen) -> bool:
        """Versperrt ein Gegner den Weg, bleibt "Track" zu weit vor ihm stehen.

        Dann geht der Bot mit dem Steuerkreuz ein Stück auf ihn zu, bis der Kampf-Knopf erscheint.
        """
        enemy = nearest_enemy(screen)
        if enemy is None or self.approaches >= MAX_APPROACHES:
            return False
        self.approaches += 1
        dx, dy = enemy[0] - PLAYER[0], enemy[1] - PLAYER[1]
        length = max(float(np.hypot(dx, dy)), 1.0)
        x, y = JOYSTICK
        log.info("Ein Gegner versperrt den Weg, gehe auf ihn zu.")
        self.bot.device.swipe(x, y, int(x + 130 * dx / length), int(y + 130 * dy / length), 1000)
        self.bot.sleep(1.5)
        return True

    def _open_chest(self, screen: Screen) -> bool:
        """Ein Knopf ohne Text gehört zu einer Truhe oder zu einem Gegner. Beides kommt vor dem Weiterlaufen."""
        chest = usable(screen) and not screen.find_all("", region=USE_LABEL, contains=True)
        if not chest or self.chests_here >= MAX_CHESTS:
            return False
        self.chests_here += 1
        self.bot.tap_point(USE, "Track", wait=3)
        after = self.bot.look()
        if after.find("Battle", region=BATTLE_AREA) and not after.is_overview():
            log.info("Gegner angesprochen")
            return True
        if self.chests == 0:
            self.bot.save_debug("story_truhe", after)
        if not after.is_overview() and not after.find("Tap to", "Skip", contains=True) and not after.popup():
            self.bot.back()  # Belohnungsfenster ohne lesbaren Hinweis
        self.chests += 1
        log.info("Truhe geöffnet")
        return True

    def _walk(self) -> bool:
        """Wartet, bis die Figur steht. Sagt, ob sie überhaupt gelaufen ist."""
        end = self.bot.clock() + MAX_WALK
        walked, still = False, 0
        if not self.bot.look().is_overview():
            return False
        first = last = self.bot.glance()
        while self.bot.clock() < end:
            self.bot.sleep(1)
            now = self.bot.glance()  # ohne Lesen, das ist unterwegs nicht nötig
            if bar_gone(first, now):
                break  # ein Gespräch oder Kampf ist aufgegangen
            if change(last, now) > MOVING:
                walked, still = True, 0
            else:
                still += 1
                if still >= 2:
                    break
            last = now
        return walked

    def _read_quest(self, screen: Screen) -> None:
        text = quest_text(screen)
        if text and quest_key(text) != quest_key(self.quest):
            if self.quest:
                self.steps += 1
            self.quest, self.events, self.idle, self.approaches, self.items = text, 0, 0, 0, 0
            self.holds, self.searched = 0, False
            self.marker_tries = self.marker_skip = 0
            self.said.clear()
            self.talked_out = False
            log.info("Story: %s", " | ".join(text))

    # ---- Grenzen ----

    def _event(self, what: str) -> None:
        log.info(what)
        self.events += 1
        if self.events > MAX_EVENTS:
            raise Stuck("Es passiert viel, aber die Quest geht nicht voran")

    def _wait_unknown(self, screen: Screen) -> None:
        """Ladebildschirme und Filme gehen von allein weiter, alles andere ist ein Fall für Menschen."""
        if screen.find("Cairn Posting"):
            # Ein Steinhaufen mit Nachrichten anderer Spieler, der hat nichts mit der Quest zu tun.
            self._event("Schwarzes Brett geschlossen")
            self.talked_out = True
            self.bot.back(wait=2)
            return
        self.unknown += 1
        if self.unknown >= MAX_UNKNOWN:
            raise Stuck("Unbekannter Bildschirm")
        self.bot.sleep(3)


def _ready(screen: Screen) -> bool:
    return not screen.is_overview() or screen.find("Track", region=TRACK_AREA) is not None


def quest_key(quest: tuple[str, ...]) -> tuple[str, str]:
    """Gleicht Lesefehler aus: "(0/" und "(0/1)" oder fehlende Leerzeichen sind dieselbe Aufgabe."""
    text = " ".join(quest).lower()
    return re.sub(r"[^a-z]", "", text), ",".join(re.findall(r"(\d+)\s*/", text))


def solution(quest: tuple[str, ...]) -> str:
    """Wie ein bekanntes Rätsel zu lösen ist, sonst nichts."""
    text = " ".join(quest).lower()
    return next((f". Lösung: {how}" for name, how in SOLUTIONS.items() if name in text), "")


def _quest_entry(screen: Screen, quest: tuple[str, ...] = ()) -> Line | None:
    """Die Quest in der Auswahl, die beim Ansprechen einer Figur erscheint.

    Links steht ein Schild wie "Starter Story", darunter in der Mitte der Titel. Der letzte Eintrag
    führt hinaus und heißt immer anders ("Leave", "Not yet."), den tippt der Bot nie an.
    """
    if screen.is_overview() or screen.find("Skip", region=SKIP_AREA):
        return None
    entries = [ln for ln in screen.lines if 1250 < ln.y < 1800]
    titles = [ln for ln in entries if ln.left > 200]
    for title in titles:
        if any(matches(title.text, text) for text in quest):
            return title
    for label in entries:
        if label.left < 200 and label.text.endswith("Story"):
            return next((ln for ln in titles if 20 < ln.y - label.y < 90), None)
    return None


def choices(screen: Screen) -> tuple[list[Line], Line | None]:
    """Die Knöpfe im Gespräch mit einer Figur und davon getrennt der letzte zum Gehen.

    Auswahlknöpfe sind weiß, der letzte ist rosa. Fehlt ein rosa Knopf, zählt der unterste weiße
    als letzter, denn auch den soll der Bot nicht zuerst nehmen.
    """
    if screen.is_overview() or stages.is_defeat(screen) or stages.in_battle(screen):
        return [], None
    options, way_out = [], None
    for line in sorted(screen.lines, key=lambda ln: ln.y):
        if not (1150 < line.y < 1800 and line.left > 150 and 480 < line.x < 620):
            continue
        # Rechts neben dem Text ist die Farbe des Knopfs zu sehen, über und unter ihm der Hintergrund.
        inside = screen.image[line.y - 25 : line.y + 26, 850:950].reshape(-1, 3)
        outside = screen.image[line.y + 62 : line.y + 66, 850:950].reshape(-1, 3)
        blue, green, red = np.median(inside, axis=0)
        if np.median(outside, axis=0)[2] > 225 or inside.std(axis=0).max() > 12:
            continue
        if red > 246 and blue > 236:
            options.append(line)
        elif 180 < red < 208 and 20 < red - blue < 50 and green < red - 15:
            way_out = line
    if way_out is None and len(options) >= 2:
        way_out = options.pop()
    return (options, way_out) if way_out else ([], None)


def _in_story(screen: Screen) -> bool:
    """Mitten in der Story: Gespräch, Auswahl bei einer Figur oder Sieg."""
    if screen.is_overview():
        return False
    talking = screen.find("Skip", region=SKIP_AREA) or _quest_entry(screen) or choices(screen)[1]
    return bool(talking or screen.find("Victory Rewards", contains=True))


def fight_over(screen: Screen) -> bool:
    ended = stages.is_defeat(screen) or screen.find("Tap to", contains=True) or screen.popup()
    return bool(ended) or screen.is_overview()


def usable(screen: Screen) -> bool:
    """Am Ziel erscheint in der Mitte ein heller runder Knopf, manchmal ohne Text."""
    x, y = USE
    patch = cv2.cvtColor(screen.image[y - 112 : y + 113, x - 112 : x + 113], cv2.COLOR_BGR2HSV)
    rows, columns = np.mgrid[-112:113, -112:113]
    light = (patch[:, :, 1] < 45) & (patch[:, :, 2] > 185)
    radius = np.hypot(rows, columns)
    # Außen herum liegt ein dunkler Ring. Helles Pflaster ist dagegen überall hell.
    return bool(light[(radius > 30) & (radius < 80)].mean() > 0.7 and light[radius > 88].mean() < 0.5)


def must_hold(screen: Screen) -> bool:
    """Ein goldener Knopf mit Hand, darüber im Bogen "TAP & HOLD"."""
    if any(re.search(r"hold", ln.text, re.I) for ln in screen.find_all("", region=HOLD_LABEL, contains=True)):
        return True
    return golden(screen) and screen.is_overview()


def golden(screen: Screen) -> bool:
    x, y = USE
    patch = cv2.cvtColor(screen.image[y - 80 : y + 81, x - 80 : x + 81], cv2.COLOR_BGR2HSV)
    rows, columns = np.mgrid[-80:81, -80:81]
    radius = np.hypot(rows, columns)
    gold = (patch[:, :, 0] > 15) & (patch[:, :, 0] < 30) & (patch[:, :, 1] > 130) & (patch[:, :, 2] > 190)
    return bool(gold[(radius > 50) & (radius < 78)].mean() > 0.7)


def quest_items(screen: Screen) -> list[tuple[int, int]]:
    """Karten mit einem Gegenstand. Sie sind hell, um sie herum ist die Spielwelt zu sehen."""
    hsv = cv2.cvtColor(screen.image, cv2.COLOR_BGR2HSV)
    light = (hsv[:, :, 1] < 50) & (hsv[:, :, 2] > 215)
    found = []
    for x, y in ITEMS:
        card = light[y - 80 : y + 65, x - 55 : x + 56].mean()
        top = light[y - 85 : y - 60, x - 55 : x + 56].mean()
        sides = np.hstack([light[y - 80 : y + 65, x - 76 : x - 68], light[y - 80 : y + 65, x + 69 : x + 75]])
        below = light[y + 97 : y + 107, x - 55 : x + 56]
        if card > 0.3 and top > 0.6 and sides.mean() < 0.06 and below.mean() < 0.06:
            found.append((x, y))
    return found


def quest_markers(screen: Screen) -> list[tuple[int, int]]:
    """Rote Rauten mit orangem Zeichen in der Spielwelt: Dort ist etwas für die Quest zu tun."""
    hue, saturation, value = cv2.split(cv2.cvtColor(screen.image, cv2.COLOR_BGR2HSV))
    red = (((hue <= 5) | (hue >= 174)) & (saturation > 190) & (value > 80)).astype(np.uint8)
    red = cv2.morphologyEx(red, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    red = cv2.morphologyEx(red, cv2.MORPH_CLOSE, np.ones((17, 17), np.uint8))
    orange = (hue >= 8) & (hue <= 22) & (saturation > 120) & (value > 200)
    found = []
    for x, y, w, h, area in cv2.connectedComponentsWithStats(red)[2][1:]:
        center = int(x + w // 2), int(y + h // 2)
        if not (60 < center[0] < 980 and 250 < center[1] < 1350 and 26 <= w <= 64 and 32 <= h <= 74):
            continue
        inside = orange[y + h // 4 : y + 3 * h // 4, x + w // 4 : x + 3 * w // 4]
        if area > 0.55 * w * h and inside.mean() > 0.3:
            found.append(center)
    return found


def _way(marker: tuple[int, int]) -> Way:
    return marker[0] - PLAYER[0], marker[1] + MARKER_ABOVE - PLAYER[1]


def walked(before: Screen, after: Screen, way: Way) -> np.ndarray | None:
    """Wie weit die Figur gegangen ist, in Bildpunkten. Die Welt verschiebt sich dabei in die andere Richtung.

    None: Die beiden Bilder passen nicht sicher zusammen, etwa weil er sehr weit gelaufen ist.
    """
    small = []
    grounds = [cv2.cvtColor(s.image[GROUND], cv2.COLOR_BGR2GRAY).astype(np.float32) for s in (before, after)]
    # Schrift und Knöpfe über der Welt bewegen sich nicht mit.
    fixed = (cv2.absdiff(*grounds) < 3).astype(np.uint8)
    fixed = cv2.morphologyEx(fixed, cv2.MORPH_OPEN, np.ones((25, 25), np.uint8)) > 0
    fixed[FIGURE] = True
    for ground in grounds:
        ground[fixed] = ground.mean()
        small.append(cv2.resize(ground, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA))
    window = cv2.createHanningWindow(small[0].shape[::-1], cv2.CV_32F)
    (x, y), sure = cv2.phaseCorrelate(*small, window)
    shift = np.array([-4 * x, -4 * y])
    possible = np.hypot(*shift) < FAR_SHIFT and np.dot(shift, _unit(way)) > -30
    return shift if sure > SURE_SHIFT and possible else None


class Route:
    """Der Weg zu einer Raute, auch um etwas herum.

    Kommt er geradeaus kaum voran, geht er quer dazu zur Seite und versucht es dort wieder geradeaus. Hilft das
    nicht, geht er dieselbe Seite weiter, jedes Mal ein längeres Stück (LEGS). Ob dort frei ist, prüft er in der
    alten Richtung, denn auf die Raute zu würde er am Hindernis entlang wieder zurückrutschen. Ist er auf der Seite
    am Ende, läuft er zurück und genauso weit auf die andere Seite. Entscheidend ist, wie weit er wirklich kam: Am 30.12.2026 rutschte er in
    kleinen Schritten an Strohballen entlang und hielt das für Fortschritt.
    """

    LEGS = (900, 1500, 2200, 3000)  # Millisekunden zur Seite
    ENOUGH = 0.4  # so viel vom erwarteten Weg gilt als vorangekommen
    MAX_CORNERS = 4

    def __init__(self, way: Way, side: int = 1) -> None:
        self.way = np.array(way, float)
        self.side, self.sides, self.leg, self.corners = side, 1, 0, 0
        self.mode, self.retreated = "gerade", False
        self.ahead = np.zeros(2)  # Richtung, in die er am Hindernis wollte
        self.along = np.zeros(2)  # Richtung zur Seite, bleibt für ein Hindernis gleich
        self.aside = 0.0  # so weit ist er schon zur Seite gegangen
        self.best = float(np.hypot(*way))
        self.pace = 0.35  # Bildpunkte je Millisekunde, wird beim Laufen gemessen
        self.heading, self.duration = np.zeros(2), 0
        self.steps: list[str] = []

    def next(self) -> tuple[Way, int] | None:
        """Richtung und Dauer des nächsten Stücks. None: Beide Seiten sind versucht."""
        if self.sides > 2 or self.corners > self.MAX_CORNERS:
            if self.retreated:
                return None
            # Auf beiden Seiten ist zu: ein ganzes Stück zurück und von dort noch einmal.
            self.retreated, self.mode = True, "weg"
            self.sides, self.leg, self.aside, self.corners = 1, 0, 0.0, 0
        if self.mode == "gerade":
            self.heading, wanted = self.way, np.hypot(*self.way) / self.pace
        elif self.mode == "seite":
            self.heading, wanted = self.along, self.LEGS[self.leg]
        elif self.mode == "vor":
            self.heading, wanted = self.ahead, 900
        elif self.mode == "weg":
            self.heading, wanted = -self.ahead, 2500
        elif self.mode == "ecke":  # auch zur Seite steht etwas, also schräg zurück
            self.heading, wanted = self.along - self.ahead, 1200
        else:
            self.heading, wanted = -self.along, abs(self.aside) / self.pace
        self.duration = int(np.clip(wanted, 300, 3000 if self.mode != "gerade" else 1500))
        far = _unit(self.heading) * 300
        return (int(far[0]), int(far[1])), self.duration

    def update(self, shift: np.ndarray, markers: list[Way]) -> None:
        """shift: So weit kam er, in Bildpunkten."""
        expected = self.pace * self.duration
        guess = self.way - shift
        near = min(markers, key=lambda m: np.hypot(*(np.array(m) - guess)), default=None)
        old = self.way
        seen = near is not None and np.hypot(*(np.array(near) - guess)) < 350
        if seen and np.hypot(*shift) > 100 and np.hypot(*(np.array(near) - old)) < 25:
            seen = False  # die Welt hat sich bewegt, diese "Raute" nicht: Das ist etwas auf dem Bildschirm
        self.way = np.array(near, float) if seen else guess
        # Die Raute ist genauer als der Vergleich der Bilder, dort stören Figur und Gras.
        done = old - self.way
        far = float(np.dot(done, _unit(self.heading)))
        self.steps.append(f"{self.mode} {self.duration} ms {far:.0f}/{np.hypot(*shift):.0f}")
        if far > 0.6 * expected:
            self.pace = float(np.clip((self.pace + far / self.duration) / 2, 0.1, 1.0))
        getattr(self, f"_after_{self.mode}")(far, min(expected, float(np.hypot(*old))))

    def _after_gerade(self, far: float, expected: float) -> None:
        now = float(np.hypot(*self.way))
        if far >= self.ENOUGH * expected and now > 60:
            if now < self.best - 60:  # wirklich näher dran als je zuvor, das nächste Hindernis zählt neu
                self.best, self.leg, self.sides, self.corners = now, 0, 1, 0
            return
        if self.leg == 0 and not self.aside:
            self.ahead = _unit(self.way)
            self.along = np.array([-self.ahead[1], self.ahead[0]]) * self.side
        self.mode = "seite" if self.leg < len(self.LEGS) else "zurück"

    def _after_vor(self, far: float, expected: float) -> None:
        if far >= self.ENOUGH * self.pace * self.duration:
            self.mode = "gerade"
        else:
            self.mode = "seite" if self.leg < len(self.LEGS) else "zurück"

    def _after_weg(self, far: float, expected: float) -> None:
        self.mode, self.best = "gerade", float(np.hypot(*self.way))

    def _after_seite(self, far: float, expected: float) -> None:
        self.aside += far
        if far < self.ENOUGH * self.pace * self.duration:
            self.corners += 1
            self.mode = "ecke"
            return
        self.leg += 1
        self.mode = "vor"

    def _after_ecke(self, far: float, expected: float) -> None:
        self.aside += 0.7 * far
        self.mode = "seite"
        if far < 0.2 * expected or self.corners > self.MAX_CORNERS // 2:  # Sackgasse
            self.mode = "zurück"

    def _after_zurück(self, far: float, expected: float) -> None:
        self.aside -= far
        if self.aside > 80 and far > 0.2 * self.pace * self.duration:
            return
        self.side, self.sides, self.leg, self.aside, self.corners = -self.side, self.sides + 1, 0, 0.0, 0
        self.along = -self.along
        self.mode = "seite"

    def trace(self) -> str:
        """Für das Protokoll: Art, Dauer und erreichte Bildpunkte jedes Stücks."""
        return "; ".join(self.steps)


def _unit(way: np.ndarray) -> np.ndarray:
    return np.array(way, float) / max(float(np.hypot(*way)), 1.0)


def nearest_enemy(screen: Screen) -> tuple[int, int] | None:
    """Wo der nächste Gegner steht. Über Gegnern steht ihr Level, die Figur ist etwas darunter."""
    found = [
        (ln.x - 30, ln.y + 130)
        for ln in screen.lines
        if 150 < ln.x < 960 and 430 < ln.y < 1100 and re.search(r"Lvl?\W*\d", ln.text)
    ]
    return min(found, key=lambda p: np.hypot(p[0] - PLAYER[0], p[1] - PLAYER[1]), default=None)


def missing_stage(screen: Screen) -> tuple[int, int] | None:
    """Liest aus "Unlock Conditions" die fehlende AFK Stage als (geschafft, nötig)."""
    for line in screen.lines:
        if m := re.search(r"AFK Stage\s*(\d+)", line.text):
            for other in screen.lines:
                count = re.fullmatch(r"(\d+)\s*/\s*(\d+)", other.text.strip())
                if count and abs(other.y - line.y) < 40 and int(count[2]) == int(m[1]) > int(count[1]):
                    return int(count[1]), int(count[2])
    return None


def unlock_time(screen: Screen) -> str:
    """Manche Gebiete öffnen erst zu einer festen Zeit: "Unlocks in 8h 31m" (25.12.2026)."""
    found = [m for line in screen.lines if (m := re.search(r"Unlocks in\s*(\d.*)", line.text))]
    return found[0][1].strip() if found else ""


def need_full_team(bot: Bot, screen: Screen) -> None:
    """Stellt das beste Team auf, füllt sonst freie Plätze und kämpft nur mit vollem Team."""
    if lineup.few_slots(screen):
        _or_stuck(lineup.fill_slots, bot)
        return
    if lineup.few_heroes(screen) and bot.config["story"]["team_auffuellen"]:
        _first_team(bot)
        return
    if bot.config["team"]["automatisch"]:
        try:
            lineup.arrange(bot)
            return
        except lineup.NotChanged as error:
            log.info("Team bleibt wie es ist: %s", error)
        except BotError as error:
            log.info("%s Versuche es ohne Ziehen.", error)
            if lineup.prepare_anywhere(bot, drag=False) < TEAM_SIZE:
                raise Stuck(str(error)) from error
            return
    count, why = lineup.placed_heroes(screen) + lineup.given_heroes(screen), ""
    if count < TEAM_SIZE and bot.config["story"]["team_auffuellen"]:
        try:
            count = lineup.fill(bot)
        except BotError as error:
            why = f" ({error})"
    if count < TEAM_SIZE or why:
        raise Stuck(f"Nur {count} von {TEAM_SIZE} Helden sind aufgestellt, bitte das Team auffüllen{why}")


def _or_stuck(action, bot: Bot):
    try:
        return action(bot)
    except BotError as error:
        raise Stuck(str(error)) from error


def _first_team(bot: Bot) -> None:
    """Am Anfang des Spiels zählt nur das Level der Helden."""
    count = _or_stuck(lineup.fill_by_level, bot)
    if count < TEAM_SIZE:
        raise Stuck(f"Nur {count} von {TEAM_SIZE} Helden ließen sich aufstellen")


def change(before: Screen, after: Screen) -> float:
    """Wie stark sich die Spielwelt zwischen zwei Bildern geändert hat."""
    small = [
        cv2.resize(cv2.cvtColor(s.image[WORLD], cv2.COLOR_BGR2GRAY), (78, 84), interpolation=cv2.INTER_AREA)
        for s in (before, after)
    ]
    return float(cv2.absdiff(*small).mean())


def quest_text(screen: Screen) -> tuple[str, ...]:
    """Titel und Schritte der verfolgten Quest, rechts unter der Karte.

    Sprechblasen ragen von links in diesen Bereich hinein und zählen nicht dazu, ebenso wenig die
    Namen von Gegnern. Unter denen steht ihr Level.
    """
    levels = [ln.y for ln in screen.lines if re.search(r"Lvl?\W*\d", ln.text)]
    lines = [
        ln
        for ln in screen.lines
        if ln.left > 600
        and ln.x < 1000
        and 340 < ln.y < 640
        and re.search(r"[a-z]{3}", ln.text)
        and not any(-5 <= y - ln.y < 50 for y in levels)
    ]
    return tuple(ln.text for ln in sorted(lines, key=lambda ln: ln.y) if ln.text != "New")


def run(bot: Bot) -> None:
    config = bot.config["story"]
    bot.ensure_game()
    # Aus einem Gespräch führt "Zurück" nicht heraus. Dort macht der Bot einfach weiter.
    if not _in_story(bot.look()):
        bot.goto_overview()
        if bot.look().find("Track", region=TRACK_AREA) is None:
            bot.save_debug("story")
            raise NotAvailable("Der Knopf 'Track' ist nicht zu sehen, vielleicht ist keine Quest ausgewählt")
        # "Track" folgt immer der ausgewählten Quest, nach Nebenquests also vielleicht der falschen.
        if not journal.main_tracked(bot.look()):
            journal.follow_main(bot)
    story = Story(bot)
    try:
        reason = story.play(bot.clock() + config["max_minuten"] * 60, config["max_kaempfe"])
    except Stuck as stop:
        bot.stay = True
        reason = f"{stop}. {CALL_FOR_HELP}, Bild siehe Ordner debug"
        bot.picture = bot.save_debug("story")
    bot.note(f"Story: {story.steps} Schritte, {story.fights} Kämpfe, {story.skips} Gespräche übersprungen")
    if story.chests:
        bot.note(f"{story.chests} Mal eine Truhe angetippt")
    if story.quest:
        bot.note("Stand: " + " | ".join(story.quest))
    bot.note(reason)
