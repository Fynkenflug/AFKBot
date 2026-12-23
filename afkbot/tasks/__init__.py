"""Alle Aufgaben: Name -> (Beschreibung, Funktion)."""

from . import (
    arena,
    ascend,
    dailies,
    dream_realm,
    guild,
    heroes,
    hourglass,
    open_quests,
    roster,
    stages,
    story,
    summon,
)

TASKS = {
    "belohnungen": ("AFK-Belohnungen und kostenlose Instant-AFK abholen", dailies.afk_rewards),
    "sanduhr": ("Kostenlose Sanduhr neben der Truhe benutzen", hourglass.run),
    "freunde": ("Freundschaftspunkte senden und empfangen", dailies.friends),
    "post": ("Post einsammeln", dailies.mail),
    "quests": ("Belohnungen der Tagesquests abholen", dailies.quests),
    "tagesquests": ("Offene Tagesquests lesen und passende Aufgaben starten", open_quests.run),
    "dream_realm": ("Kostenlose Dream-Realm-Versuche nutzen", dream_realm.run),
    "arena": ("Kostenlose Arena-Kämpfe bestreiten", arena.run),
    "gilde": ("Gildenquests und Gildenbelohnungen abholen", guild.rewards),
    "gilden_kampagne": ("Union Campaign weiterspielen", stages.union_campaign),
    "events": ("Freie Event-Belohnungen abholen", dailies.events),
    "leveln": ("Haupthelden gemeinsam leveln", heroes.level_up),
    "ausruestung": ("Bessere Ausrüstung anlegen", heroes.equip),
    "helden_scan": ("Eigene Helden für den Guide auslesen", roster.scan),
    "aufstieg_vorschau": ("Nächsten Aufstieg im Spiel ansehen, ohne ihn zu bestätigen", ascend.preview),
    "beschwoeren": ("Mit vorhandenen Einladungen beschwören", summon.run),
    "story": ("Story weiterspielen", story.run),
    "stages": ("AFK Stages pushen", stages.afk_stages),
    "saison_stages": ("Saison-Stages pushen", stages.season_stages),
}
