"""Neben- und Stadtquests spielen, solange die Hauptquest nicht weitergeht.

Der Bot sucht sich im Questbuch eine Quest aus und spielt sie wie die Story. Kommt er nicht weiter,
nimmt er die nächste. Am Ende verfolgt er wieder die Hauptquest.
"""

from __future__ import annotations

import logging
from collections import Counter
from datetime import date

from ..bot import Bot
from ..errors import BotError
from ..vision import Screen, matches
from . import journal, story

log = logging.getLogger("afkbot")

MAX_ATTEMPTS = 3  # so oft macht er in einem Lauf bei derselben Quest weiter
# Hier kam er heute nicht weiter. Gilt bis zum nächsten Tag oder bis der Bot neu startet.
given_up: dict[str, date] = {}


class Finished(Exception):
    """Die Quest wird nicht mehr verfolgt, sie ist also fertig."""


class SideQuest(story.Story):
    def __init__(self, bot: Bot, title: str) -> None:
        super().__init__(bot)
        self.titles = [title]
        self.other = 0

    def _world(self, screen: Screen) -> None:
        text = story.quest_text(screen)
        if text and not self._same(text):
            if not self.quest and len(text) > 1 and not journal.main_tracked(screen):
                self.titles.append(text[1])  # in der Hauptansicht steht der Titel etwas anders da
            else:
                self.other += 1
                if self.other >= 2:
                    raise Finished
                self.bot.sleep(2)
                return
        self.other = 0
        super()._world(screen)

    def _same(self, text: tuple[str, ...]) -> bool:
        return any(matches(line, title, contains=True) for line in text for title in self.titles)

    def _unlock_area(self, screen: Screen) -> None:
        raise story.Stuck("Das Gebiet dafür ist noch gesperrt")


class Tour:
    def __init__(self, bot: Bot) -> None:
        self.bot, self.config = bot, bot.config["nebenquests"]
        self.end = bot.clock() + self.config["max_minuten"] * 60
        self.attempts: Counter = Counter()
        self.done = self.steps = self.fights = 0

    def run(self) -> None:
        for tab in (journal.STORY, journal.TOWN):
            while self.bot.clock() < self.end and (card := self._next(tab)):
                self._play(card)
                if not self._listed(tab, card.title):
                    log.info("Geschafft: %s", card.title)
                    self.done += 1

    def _next(self, tab: str) -> journal.Card | None:
        """Die erste Quest in der Liste, bei der er noch nicht aufgegeben hat. Das Bild bleibt dort stehen."""
        for shown in journal.scroll_through(self.bot, tab):
            for card in shown:
                if self._open(card.title):
                    return card
        return None

    def _open(self, title: str) -> bool:
        return not any(matches(title, old) and day == date.today() for old, day in given_up.items())

    def _listed(self, tab: str, title: str) -> bool:
        return any(
            matches(card.title, title) for shown in journal.scroll_through(self.bot, tab) for card in shown
        )

    def _play(self, card: journal.Card) -> None:
        bot = self.bot
        log.info("Nebenquest: %s", card.title)
        self.attempts[card.title] += 1
        quest, reason = SideQuest(bot, card.title), ""
        try:
            journal.follow(bot, card)
            minutes = self.config["minuten_je_quest"]
            quest.play(min(self.end, bot.clock() + minutes * 60), self.config["max_kaempfe"])
        except Finished:
            pass
        except (story.Stuck, BotError) as error:
            reason = str(error)
            bot.save_debug("nebenquest")
        self.steps += quest.steps
        self.fights += quest.fights
        # Ohne einen einzigen Schritt lohnt sich heute kein zweiter Versuch.
        if not quest.steps or self.attempts[card.title] >= MAX_ATTEMPTS:
            given_up[card.title] = date.today()
        if reason:
            bot.note(f"{card.title}: {reason}")


def run(bot: Bot) -> None:
    tour = Tour(bot)
    try:
        tour.run()
    finally:
        # Die Zahlen zählen auch dann, wenn unterwegs etwas schiefging.
        bot.note(f"{tour.done} Nebenquests geschafft")
        bot.note(f"{tour.steps} Schritte in Nebenquests, {tour.fights} Kämpfe")
    # Sonst spielte die Aufgabe "story" als Nächstes die Nebenquest weiter.
    journal.follow_main(bot)
