# AFKBot

Ein Bot für AFK Journey auf BlueStacks 5 (Windows). Er macht Bildschirmfotos über ADB, liest die Knöpfe per Texterkennung und tippt sie an. Er verändert weder das Spiel noch dessen Daten.

> **Risiko:** Spielehersteller verbieten Bots in der Regel und können Konten sperren. Die Nutzung ist deine Entscheidung, am besten nicht mit einem Konto, das du nicht verlieren willst.

## Einrichten

Auf dem PC, auf dem BlueStacks läuft:

1. In BlueStacks unter **Einstellungen > Anzeige** Hochformat **1080 x 1920** wählen.
2. Unter **Einstellungen > Erweitert** **Android Debug Bridge** einschalten und speichern.
3. AFK Journey einmal von Hand starten, anmelden und die Spielsprache auf **Englisch** stellen.
4. [Python](https://www.python.org/downloads/) 3.11 oder neuer installieren.
5. `installieren.bat` doppelklicken.
6. Im Spiel zur Hauptansicht gehen und `testen.bat` doppelklicken. Am Ende muss „Hauptansicht erkannt: ja“ stehen. Der Test tippt nichts an.

## Benutzen

`starten.bat` führt alle Aufgaben aus `config.toml` aus. Einzelne Aufgaben startest du in der Eingabeaufforderung, zum Beispiel:

    starten.bat post freunde

Abbrechen geht jederzeit mit Strg+C.

| Aufgabe | Was sie macht |
|---|---|
| `belohnungen` | AFK-Belohnungen und kostenlose Instant-AFK |
| `freunde` | Freundschaftspunkte senden und empfangen |
| `post` | Post einsammeln |
| `quests` | Belohnungen der Tagesquests |
| `dream_realm` | kostenlose Dream-Realm-Versuche |
| `arena` | kostenlose Arena-Kämpfe gegen den linken Gegner |
| `gilde` | Gildenquests und Gildenbelohnungen |
| `gilden_kampagne` | Union Campaign (nicht im Standardlauf) |
| `events` | sichtbare „Claim“-Knöpfe auf der Event-Startseite |
| `leveln` | die fünf Haupthelden gemeinsam leveln („Level Up All“) |
| `ausruestung` | Ausrüstungstruhen öffnen und bessere Ausrüstung anlegen |
| `helden_scan` | eigene Helden auslesen (im Standardlauf alle sieben Tage) |
| `stages` | AFK Stages (nicht im Standardlauf) |
| `saison_stages` | Saison-Stages |

Bei Stages probiert der Bot zuerst die eigene Aufstellung und kopiert danach empfohlene. Das überschreibt die eigene Aufstellung für diesen Modus.

## Autonom laufen lassen

1. **Bericht einrichten (optional):** In Discord im gewünschten Kanal unter **Kanal bearbeiten > Integrationen > Webhooks** einen Webhook anlegen und die Adresse kopieren. Dann `discord-einrichten.bat` starten und sie einfügen. Die Adresse ist geheim: Wer sie kennt, kann in den Kanal schreiben. Sie wird nur in `discord.txt` gespeichert.
2. **Ausprobieren:** BlueStacks schließen und `auto.bat` starten. Der Bot startet BlueStacks und das Spiel, erledigt alle Aufgaben, schickt den Bericht und schließt BlueStacks wieder.
3. **Täglich starten:** `zeitplan.bat` starten und eine Uhrzeit eingeben. Mit `aus` schaltet ihr den Zeitplan wieder ab.

Der PC muss dafür an und der Nutzer angemeldet sein. Aus dem Energiesparmodus weckt Windows ihn, wenn die Energieoptionen das erlauben. Verpasste Läufe holt Windows nach.

So hilft sich der Bot selbst:

- Fehlgeschlagene Aufgaben versucht er am Ende noch einmal.
- Bricht die Verbindung zu BlueStacks ab, verbindet er sich bis zu zweimal neu und macht bei der offenen Aufgabe weiter.
- Nach vier Fehlern hintereinander oder nach `max_stunden` hört er auf und berichtet das.
- Er läuft nie doppelt und löscht eigene Fehlerbilder nach zwei Wochen.

Bei Fehlern schickt er bis zu drei Bildschirmfotos mit. Abschalten geht mit `bilder_senden = false`.

## Helden leveln

Alle Helden bekommen automatisch das Level des schwächsten der fünf Haupthelden in der Resonating Hall. Der Bot levelt deshalb alle fünf gemeinsam. Er verbraucht dabei Gold, Erfahrung und Essenz, bis nichts mehr geht. Wer sparen will, entfernt `leveln` in `config.toml` aus der Aufgabenliste.

Nicht automatisch: Aufstiege, exklusive Ausrüstung, Schmieden und die Auswahl der Haupthelden.

## Abgleich mit aktuellen Guides

Nach jedem Lauf, aber höchstens einmal am Tag, lädt der Bot die Rangliste von [gacha.gg](https://www.gacha.gg/afk-journey/tier-list) und schreibt `guide.txt`: eure Helden nach Wichtigkeit sortiert, mit allen Auf- und Abstiegen seit der letzten Änderung. Sofort geht es mit `guide.bat`, auch ohne BlueStacks.

### Eigene Helden

`helden-scannen.bat` liest eure Helden aus dem Spiel: Name, Aufstieg und EX-Stufe. Der Bot blättert dafür in der Resonating Hall durch alle Helden, das dauert einige Minuten. Er tippt dabei nur auf „weiter“ und gibt nichts aus. Im Standardlauf wiederholt er das alle sieben Tage. Das Ergebnis steht in `helden.json`.

Schaut nach dem ersten Scan in `guide.txt`, ob Aufstieg und EX-Stufe stimmen. Falsches korrigiert ihr in `config.toml` unter `[guide]`, diese Angaben haben Vorrang:

    helden = [
      "Rolan, Supreme+, EX10",
      "Gunnar, Mythic+, EX5",
    ]

Dann steht in `guide.txt` auch ein Investitionsplan: das Ziel je Held, die restlichen Kopien, Eicheln und Essenzen und die Reihenfolge der nächsten Schritte.

Der Plan richtet sich nach der Spielphase. Der Bot erkennt sie an der Zahl eurer Helden auf Supreme+, mit `phase` in `config.toml` legt ihr sie selbst fest.

| Phase | Erkannt an | Strategie |
|---|---|---|
| Early Game | weniger als 5 auf Supreme+ | ein Team aus fünf Helden: alle auf Mythic+, dann auf Supreme+, EX+10 |
| Mid Game | 5 bis 24 auf Supreme+ | in die Breite: S und A auf Supreme+ und EX+15, B erst auf Mythic+ und EX+10, dann Supreme+ |
| Late Game | ab 25 auf Supreme+ | S und A auf Supreme+, dann Paragon, und bis EX+25; B auf Supreme+ und EX+10 |

Seltene Fraktionen (Celestial, Hypogean, Dimensional) zählen schon ab Stufe B zu den wichtigen Helden. Stufe C lohnt sich höchstens bis EX+10, Stufe D gar nicht.

Die Grenze von 25 stammt aus dem Spiel, denn ab da gibt es Paragon. Die Grenze von 5 und die Ziele je Phase sind Faustregeln.

Täglich geladen wird nur die Einstufung der Helden. Kosten und Faustregeln stehen fest in `afkbot/invest.py` und müssen nach großen Spieländerungen geprüft werden. Die Reihenfolge lehnt sich an den Exclusive Equipment Guide von Yaphalla an, die Kosten stammen von Prydwen und gacha.gg. Der Plan ist nur eine Empfehlung: Der Bot gibt deswegen im Spiel nichts aus. Abschalten geht mit `aktiv = false`.

## Schutz vor Ausgaben

Popups, in denen Wörter wie Diamonds, Gold, Spend oder Purchase stehen, lehnt der Bot immer ab. Unbekannte Popups lehnt er ab und speichert ein Bild davon. Zwei Ausnahmen: Beim Kopieren einer Aufstellung und während eines Kampfes bestätigt er auch unbekannte Popups, solange kein solches Wort darin steht.

## Wenn etwas nicht klappt

Bei Fehlern speichert der Bot ein Bildschirmfoto und die erkannten Texte im Ordner `debug`. Dort sieht man meist sofort, welcher Knopf anders heißt oder woanders liegt. Auf den Bildern kann der Spielername stehen, also vor dem Weitergeben kurz ansehen.

- **Kein passender Emulator gefunden:** Die Adresse aus BlueStacks (**Einstellungen > Erweitert**) in `config.toml` unter `adresse` eintragen.
- **Harmloses Popup wird abgelehnt:** Seinen Text in `afkbot/bot.py` bei `HARMLESS` ergänzen.

## Aufbau

- `afkbot/device.py`: Verbindung zu BlueStacks
- `afkbot/vision.py`: Texte und Popups erkennen
- `afkbot/bot.py`: Tippen, Navigation, Popups
- `afkbot/guide.py`: Abgleich mit der Rangliste
- `afkbot/invest.py`: Kosten und Faustregeln für den Investitionsplan
- `afkbot/runner.py`: Ablauf, Wiederholungen, Neuverbindung
- `afkbot/bluestacks.py`, `schedule.py`, `discord.py`: Start, Zeitplan, Bericht
- `afkbot/tasks/`: die Aufgaben

Eine neue Aufgabe ist eine Funktion `def name(bot)`, die in `afkbot/tasks/__init__.py` eingetragen wird.

Tests: `pip install pytest`, dann `python -m pytest`. Sie laufen gegen ein simuliertes Spiel.

## Dank

Die Menüwege und Bildschirmpositionen orientieren sich an [AdbAutoPlayer](https://github.com/AdbAutoPlayer/AdbAutoPlayer) (MIT-Lizenz).
