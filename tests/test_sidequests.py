import cv2
import numpy as np
import pytest
from fake_game import GREEN, OVERVIEW

from afkbot.tasks import TASKS, journal, sidequests, story
from afkbot.vision import Line, Screen

MAIN = "Corrupted Outcome"
BRADDUCK, MERLIN, HOLISTONE = "Where is Bradduck?", "Who is Merlin?", "Holistone Crisis"


@pytest.fixture(autouse=True)
def fresh():
    sidequests.given_up.clear()


class Book:
    """Questbuch und Hauptansicht. Je Quest: so viele Schritte fehlen, None heißt, er kommt nie voran."""

    def __init__(self, game, side, town):
        self.game, self.lists = game, {journal.STORY: dict(side), journal.TOWN: dict(town)}
        self.tab, self.tracked, self.started = journal.STORY, MAIN, []
        self.top, self.fresh, self.walk_until = 0, False, -1.0
        actions = {journal.BOOK: self.open, story.TRACK: self.track, story.USE: self.use}
        game.add("overview", [], actions)
        game.screens["overview"]["texts"] = self.world
        game.add("journal", [])
        game.screens["journal"]["texts"] = self.page
        game.add("talk", [("Rowan", 203, 1308), ("Skip", 997, 1851)],
                 {(997, 1851): lambda: game.ask(story.SKIP_QUESTION + "?", then=self.step)})  # fmt: skip
        self.plain, self.tap = game.screenshot, game.tap
        game.screenshot, game.tap, game.swipe = self.screenshot, self.touch, self.swipe

    def open(self):
        self.game.state, self.tab, self.top = "journal", journal.STORY, 0

    def left(self):
        return next((quests[self.tracked] for quests in self.lists.values() if self.tracked in quests), 9)

    def world(self):
        self.game.main_quest = self.tracked == MAIN
        return [*OVERVIEW, ("Starter Story", 759, 361), (self.tracked, 840, 412),
                (f"Talk to Rowan ({self.left()}/9)", 848, 494), ("Track", 778, 1461)]  # fmt: skip

    def shown(self):
        """(Titel, Höhe des Knopfs) im sichtbaren Teil, je 384 Punkte auseinander wie im Spiel."""
        rows = [(MAIN, 620 - self.top)] if self.tab == journal.STORY else []
        first = 1118 if self.tab == journal.STORY else 599
        rows += [(t, first + 384 * i - self.top) for i, t in enumerate(self.lists[self.tab])]
        return [(title, y) for title, y in rows if 580 < y < 1530]

    def page(self):
        head = "Temporal Journal" if self.tab == journal.STORY else "Town Questsi"
        lines = [(head, 298, 65), ("Story Quests", 327, 1628), ("Town Quests", 863, 1638), ("回", 103, 1521)]
        if self.tab == journal.STORY and 600 < 1023 - self.top < 1530:
            lines.append(("Side Quest", 198, 1023 - self.top))
        for title, y in self.shown():
            lines.append((title, 250, y + 20))
            if title == self.tracked:
                lines.append(("Tracking.", 914, y))
        return lines

    def screenshot(self):
        image, game = self.plain(), self.game
        if game.popup:
            return image
        if game.state == "journal":
            for title, y in self.shown():
                if title != self.tracked:
                    cv2.circle(image, (986, y), 39, GREEN, -1)
        elif game.state == "overview":
            if game.now < self.walk_until:
                image[300:1000, 200:900] = int(game.now * 77) % 200 + 20
            elif self.fresh:
                cv2.circle(image, story.USE, 82, (225, 230, 232), -1)
        return image

    def touch(self, x, y):
        if self.game.state != "journal" or self.game.popup:
            self.tap(x, y)
        elif y > 1600:
            self.tab, self.top = (journal.TOWN if x > 600 else journal.STORY), 0
        else:
            title = next(t for t, row in self.shown() if abs(row - y) < 40 and abs(x - 986) < 40)
            self.game.ask(story.TELEPORT_QUESTION + "?", then=lambda: self.choose(title))

    def choose(self, title):
        self.started.append(title)
        self.tracked, self.game.state, self.fresh = title, "overview", False

    def swipe(self, _x1, y1, _x2, y2, _ms):
        if self.game.state == "journal":
            last = max(0, 384 * (len(self.lists[self.tab]) - 1))
            self.top = min(self.top + y1 - y2, last)

    def track(self):
        if self.left() is not None and not self.fresh:
            self.walk_until, self.fresh = self.game.now + 6, True

    def use(self):
        if self.fresh and self.game.now >= self.walk_until:
            self.game.state = "talk"

    def step(self):
        self.game.state, self.fresh = "overview", False
        quests = next(q for q in self.lists.values() if self.tracked in q)
        quests[self.tracked] -= 1
        if not quests[self.tracked]:
            del quests[self.tracked]
            self.tracked = MAIN


def run(game, tmp_path, name="nebenquests", **options):
    bot = game.bot(tmp_path, nebenquests=options)
    TASKS[name][1](bot)
    return bot.notes


def test_side_and_town_quests_are_played(game, tmp_path):
    book = Book(game, {BRADDUCK: 2, MERLIN: 1, "Spirits in Distress": 1, "Golden Rose": 1}, {HOLISTONE: 1})
    notes = run(game, tmp_path, max_minuten=90)
    assert book.started == [BRADDUCK, MERLIN, "Spirits in Distress", "Golden Rose", HOLISTONE]
    assert notes[0] == "5 Nebenquests geschafft"
    assert book.tracked == MAIN
    assert game.state == "overview"


def test_stuck_quest_is_skipped_and_the_main_quest_is_tracked_again(game, tmp_path):
    book = Book(game, {BRADDUCK: None, MERLIN: 1}, {})
    notes = run(game, tmp_path, max_minuten=90)
    assert book.started == [BRADDUCK, MERLIN]
    assert notes[0].startswith(f"{BRADDUCK}: 'Track' bringt uns nicht weiter")
    assert "1 Nebenquests geschafft" in notes
    assert not any(story.CALL_FOR_HELP in note for note in notes)
    # Bradduck bleibt für heute liegen.
    assert run(game, tmp_path, max_minuten=90)[0] == "0 Nebenquests geschafft"
    assert book.started == [BRADDUCK, MERLIN]


def test_quest_that_is_already_tracked_goes_on(game, tmp_path):
    book = Book(game, {BRADDUCK: 1}, {})
    book.tracked = BRADDUCK
    assert "1 Nebenquests geschafft" in run(game, tmp_path)
    assert book.started == []


def test_story_returns_to_the_main_quest_first(game, tmp_path):
    """Am 27.12.2026 war nach einem Test noch eine Nebenquest ausgewählt."""
    book = Book(game, {BRADDUCK: None}, {})
    book.tracked = BRADDUCK
    journal_bot = game.bot(tmp_path)
    journal.follow_main(journal_bot)
    assert book.started == [MAIN]
    journal_bot.sleep(1)
    assert journal.main_tracked(journal_bot.look())


def test_cards_of_the_real_journal():
    image = np.zeros((1920, 1080, 3), np.uint8)
    cv2.circle(image, (986, 1118), 39, GREEN, -1)
    cv2.rectangle(image, (816, 600), (1028, 671), GREEN, -1)  # "Tracking..." ist breiter
    lines = [("Tracking.", 914, 638), ("回", 103, 661), (MAIN, 353, 663), ("Dark Forest", 172, 712),
             (BRADDUCK, 347, 1138), ("Golden Wheatshire", 215, 1190), ("Tracking", 990, 1591)]  # fmt: skip
    screen = Screen(image, [Line(t, x, y, max(x - 200, 60)) for t, x, y in lines])
    assert [(c.title, c.button is None) for c in journal.cards(screen)] == [(MAIN, True), (BRADDUCK, False)]
