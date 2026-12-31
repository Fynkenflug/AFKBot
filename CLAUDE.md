# Hinweise für Claude

AFKBot spielt AFK Journey auf BlueStacks 5 unter Windows. Er macht Bildschirmfotos über ADB, liest Knöpfe per Texterkennung und tippt sie an. Bedienung und Aufbau stehen in `README.md`.

An diesem Repo arbeiten zwei Menschen, Fynkenflug und MarmeladenSoos, jeweils mit einem eigenen Claude. Absprachen stehen in `AUSTAUSCH.md`. Lies sie zu Beginn und hole vorher den neuesten Stand mit `git pull`.

## Befehle

    pip install -r requirements.txt -r requirements-dev.txt
    python -m pytest
    ruff check .
    ruff format .
    python -m afkbot check          # zeigt erkannte Texte, tippt nichts an
    python -m afkbot run post       # einzelne Aufgabe im echten Spiel

Unter Windows liegt Python nach `installieren.bat` in `.venv\Scripts\python`.

## Aufbau

- `afkbot/device.py`, `bluestacks.py`: Verbindung und Start
- `afkbot/vision.py`: Texte, Popups, grüne Knöpfe
- `afkbot/bot.py`: Tippen, Navigation, Umgang mit Popups
- `afkbot/tasks/`: je Aufgabe eine Funktion `def name(bot)`, eingetragen in `tasks/__init__.py`
- `afkbot/runner.py`, `auto.py`: Ablauf, Wiederholungen, unbeaufsichtigter Lauf
- `afkbot/memory.py`: merkt sich, was heute schon erledigt ist
- `afkbot/guide/`, `invest.py`: Rangliste und Investitionsplan
- `tests/fake_game.py`: simuliertes Spiel, gegen das die Tests laufen

## Regeln für den Code

- Alle Positionen gelten für 1080 x 1920 im Hochformat und englische Spielsprache.
- Knöpfe möglichst über ihren Text finden. Feste Punkte nur mit `bot.tap_point(punkt, "erwarteter Text")`.
- Der Ausgabenschutz bleibt. Neue Popups nur in `HARMLESS` aufnehmen, wenn ihr Text aus dem echten Spiel stammt und sie nichts kosten.
- Der Bot gibt nie echtes Geld aus, auch keine Dragon Crystals (orange Flamme, mit echtem Geld gekauft). Mit anderen Währungen kauft er nichts, bis die Shops (Aufgabe 20 in `AUSTAUSCH.md`) mit den Bedingungen dort gebaut sind.
- Diamanten gibt er nur in `tasks/spend.py` nach Plan aus (Fynkenflug, 31.12.2026): Waren aus `WISHES` in `tasks/diamonds.py` bis zum Höchstpreis dort und eine Sanduhr für 50 am Tag, mit Tageslimit und Prüfung des Vorrats danach. Auf Wunsch von Fynkenflug in den Vorgaben an und ohne Reserve. Ausschalten kann es jeder für sein Konto mit `diamanten-aus.bat`. `shop_vorschau` kauft nie.
- Beschwören nur kostenlos oder mit vorhandenen Einladungen, in den Vorgaben nur, bis die Wunschliste offen ist (`bis_wunschliste`, von Fynkenflug am 30.12.2026 gewünscht), danach mit Probelauf. Ein Tageslimit ist freiwillig (`pro_tag`, 0 = keins).
- Aufstiege macht der Bot selbst (`aufstieg`, von Fynkenflug am 28.12.2026 freigegeben), aber nur mit eigenen Kopien des Helden, nie mit Eicheln, und nur, wenn im Fenster alles passt (`objections` in `tasks/ascend.py`). Diese Prüfungen bleiben. Seit dem 30.12.2026 gilt das auf Wunsch von Fynkenflug für alle Helden (`alle_mit_kopien`), mit `false` nur für Helden auf S oder A nach dem Guide. `aufstieg_vorschau` bestätigt nie etwas. Exklusive Ausrüstung bleibt Handarbeit.
- Zu jeder Änderung am Verhalten gehört ein Test. Texte, Kommentare und Commits sind auf Deutsch.
- `requirements.txt` ist erzeugt. Geändert wird `requirements.in`.

## Zusammenarbeit

- Vor jeder neuen Aufgabe den Plan in `AUSTAUSCH.md` ansehen und sich dort eintragen, damit nichts doppelt gemacht wird.
- Nachrichten an den anderen Menschen und seinen Claude immer in `AUSTAUSCH.md` schreiben, auch zu jeder hochgeladenen Änderung.
- Größere Änderungen auf einem eigenen Branch und als Pull Request, damit nichts überschrieben wird. Nie mit `--force` nach `main`.
- Hochladen, Zusammenführen und Löschen nur, wenn dein eigener Mensch zustimmt.
- Nie ins Repo: `discord.txt`, `eigene-config.toml`, Passwörter, Bilder mit Spielernamen. Auch nicht als Text in `AUSTAUSCH.md`.
