# AFKBot

Ein Bot für AFK Journey auf BlueStacks 5 (Windows). Er macht Bildschirmfotos über ADB, liest die Knöpfe per Texterkennung und tippt sie an. Er verändert weder das Spiel noch dessen Daten.

> **Risiko:** Spielehersteller verbieten Bots in der Regel und können Konten sperren. Die Nutzung ist eure Entscheidung, am besten nicht mit einem Konto, das ihr nicht verlieren wollt.

## Einrichten

Auf dem PC, auf dem BlueStacks läuft:

1. In BlueStacks unter **Einstellungen > Anzeige** Hochformat **1080 x 1920** wählen.
2. Unter **Einstellungen > Erweitert** **Android Debug Bridge** einschalten und speichern.
3. AFK Journey einmal von Hand starten, anmelden und die Spielsprache auf **Englisch** stellen.
4. Python 3.11 bis 3.14 wird gebraucht. Fehlt es, lädt `installieren.bat` Python 3.13 von python.org und installiert es.
5. `installieren.bat` doppelklicken.
6. Im Spiel zur Hauptansicht gehen und `testen.bat` doppelklicken. Am Ende muss „Hauptansicht erkannt: ja“ stehen. Der Test tippt nichts an.

## Benutzen

`starten.bat` führt alle eingestellten Aufgaben aus. Einzelne Aufgaben startet ihr in der Eingabeaufforderung, zum Beispiel:

    starten.bat post freunde

Abbrechen geht jederzeit mit Strg+C.

Startet ihr den Bot mehrmals am Tag, lässt er aus, was er gerade erst abgeholt hat: Belohnungen, Geschenke und Beschwören zwei Stunden lang, Post, Freunde, Gilde und Events vier, Arena, Dream Realm und Inventar bis zum nächsten Tag im Spiel (1 Uhr, im Sommer 2 Uhr). Einzeln gestartete Aufgaben laufen immer. Soll alles noch einmal laufen, löscht ihr `abgeholt.json`. Ganz ausschalten geht mit `merken = false` unter `[ablauf]`.

**Einstellungen** gehören in `eigene-config.toml`. Dort steht nur, was von den Vorgaben abweichen soll. Was es gibt, ist in `config.toml` erklärt. Die eigene Datei bleibt bei Updates erhalten.

| Aufgabe | Was sie macht |
|---|---|
| `belohnungen` | AFK-Belohnungen, Belohnungen für geschaffte AFK Stages und kostenlose Instant-AFK |
| `diamanten` | Diamanten nach Plan ausgeben: täglich der Invite Letter im Gilden-Shop (höchstens 210) und eine Sanduhr (50), solange genug da sind. Von selbst im täglichen Lauf und in `spielen.bat`. Tageslimit und Reserve stehen unter `[diamanten]`. Ausschalten mit `diamanten-aus.bat`, wieder einschalten mit `diamanten-an.bat` |
| `sanduhr` | Sanduhr neben der Truhe („Instant AFK“) zweimal benutzen, nur kostenlos |
| `geschenke` | alle Symbole der Hauptansicht mit einem Geschenk öffnen und abholen, was kostenlos ist (nicht im Standardlauf) |
| `freunde` | Freundschaftspunkte senden und empfangen, Anfragen stärkerer Spieler annehmen (aus mit `annehmen = false` unter `[freunde]`) |
| `freunde_vorschau` | zählen, wie viele Freunde lange nicht im Spiel waren. Gelöscht wird dabei niemand (nicht im Standardlauf). Mit `loeschen = true` unter `[freunde]` löscht `freunde` sie, höchstens drei am Tag |
| `post` | Post einsammeln |
| `quests` | Belohnungen der Tagesquests und fertige Growth Trials, dazu alle Schlüssel bei Lucky Flip benutzen |
| `inventar` | überzählige Ausrüstung einschmelzen („Quick Recycle“, nur grüne und blaue Teile) und ab 60 Seelensteinen einen zufälligen Helden holen (nicht im Standardlauf, in `spielen` einmal am Tag nach dem Ausrüsten). Einschmelzen aus: `einschmelzen = false` unter `[inventar]` |
| `tagesquests` | offene Tagesquests lesen, passende erlaubte Aufgaben starten, Belohnungen abholen (nicht im Standardlauf) |
| `dream_realm` | kostenlose Dream-Realm-Versuche, mit eigenem Team je Boss. Euer Platz steht danach im Bericht, auch der Rang der Arena, jeweils mit dem Wert vom Spieltag davor (`plaetze.json`) |
| `arena` | kostenlose Arena-Kämpfe. Er greift unter den schwächeren Gegnern den mit den meisten Punkten an. Sind alle stärker, lässt er höchstens zweimal neue suchen |
| `gilde` | Gildenquests und Gildenbelohnungen |
| `gilden_kampagne` | Union Campaign (nicht im Standardlauf) |
| `events` | sichtbare „Claim“-Knöpfe auf der Event-Startseite |
| `leveln` | neue Helden freischalten („Unlock“), die fünf Haupthelden gemeinsam leveln („Level Up All“), danach einzeln |
| `ausruestung` | Ausrüstungstruhen öffnen und bessere Ausrüstung anlegen |
| `helden_scan` | eigene Helden auslesen und ihre Bilder für die Aufstellung merken, nur auf eurem PC (im Standardlauf alle sieben Tage) |
| `aufstieg_vorschau` | den nächsten Aufstieg laut Guide im Spiel ansehen, ohne ihn zu bestätigen (nicht im Standardlauf) |
| `aufstieg` | alle Helden aufsteigen lassen, bei denen es nur eigene Kopien kostet, nie mit Eicheln (nicht im Standardlauf, aber in `spielen`). Mit `alle_mit_kopien = false` unter `[aufstieg]` nur Helden auf S oder A nach dem Guide |
| `team_vorschau` | das beste Team aus euren Helden nach der Rangliste nennen und in der Aufstellung suchen, ohne etwas aufzustellen (nicht im Standardlauf) |
| `shop_vorschau` | im Emporium Waren und Preise lesen und nach dem Guide nennen, was sich lohnt, auch für Diamanten (Reserve und Tageslimit unter `[diamanten]`), ohne etwas zu kaufen (nicht im Standardlauf) |
| `team_aufstellen` | das beste Team in den AFK Stages aufstellen, falsche Helden austauschen, jeden auf seinen Platz ziehen (Tank an die Spitze, Fernkämpfer dahinter, siehe `tasks/places.py`) und einmal kämpfen, denn erst dann speichert das Spiel die Aufstellung. Doppelklick auf `team-aufstellen.bat` (nicht im Standardlauf). Vor Kämpfen in Story, Stages, Türmen, Arena, Dream Realm und bei Truhen macht der Bot das selbst, nur nicht zwischen zwei Kämpfen von Auto Battle, mit eigenem Team je Modus: zuerst ein fertiges Team aus einem Guide, sonst nach der Rangliste. In den AFK Stages zählt er den Fraktionsbonus mit, probiert nach einer Niederlage nur noch ein zweites Team und merkt sich beide in `teams.json`. Abschalten: `automatisch = false` unter `[team]` |
| `tuerme` | Legend Trial: in jedem offenen Turm das beste Team der Fraktion aufstellen und hochkämpfen. Doppelklick auf `tuerme.bat`, auch in `spielen.bat` enthalten |
| `nebenquests` | Side Quests und Town Quests aus dem Questbuch spielen, danach wieder die Hauptquest verfolgen. Doppelklick auf `nebenquests.bat`. Nicht in `spielen.bat` enthalten |
| `truhen` | Truhen auf der Karte suchen, mit dem Schuh hinlaufen und sie öffnen. Erst die goldenen, dann die braunen mit Boss. Doppelklick auf `truhen.bat` (nicht im Standardlauf). In `spielen.bat` als Allerletztes enthalten |
| `beschwoeren` | mit allen vorhandenen Einladungen beschwören, nie mit Diamanten. Ein Tageslimit ist mit `pro_tag` möglich. In den Vorgaben beschwört er nur, bis die Wunschliste offen ist (`bis_wunschliste`), und spart danach. Mit `probelauf = false` beschwört er immer. Vorher stellt er einmal am Tag die Wunschliste ein |
| `wunschliste` | auf der Wunschliste der Noble Tavern schwächere Helden austauschen: zuerst eigene Wünsche (`ziele` unter `[guide]`), dann nach der Anleitung von Prydwen. Wer Supreme+ erreicht hat, wird ersetzt. Helden, bei denen eine Kopie genügt, kommen nur, bis ihr sie habt. Beschwört nichts (nicht im Standardlauf). Automatisch aus: `wunschliste_einstellen = false` unter `[beschwoeren]` |
| `story` | Story weiterspielen: hinlaufen, Gespräche überspringen, freie Plätze im Team auffüllen, kämpfen. Hält bei Rätseln an (nicht im Standardlauf). Doppelklick auf `story.bat` |
| `stages` | AFK Stages (nicht im Standardlauf) |
| `stages_empfohlen` | AFK Stages mit empfohlenen Aufstellungen aus „Records“ versuchen, wenn das eigene Team nicht reicht (nur einzeln, nicht in `spielen.bat`) |
| `saison_stages` | Saison-Stages |
| `grafik` | Grafik im Spiel auf sparsam stellen: 30 Bilder je Sekunde, „Balanced“ und „Energy Saver“, dazu die Animation der Ultimates aus (nicht im Standardlauf). Mit `automatisch = true` unter `[grafik]` macht der Bot das am Anfang einmal von selbst |
| `codes` | veröffentlichte Promo-Codes auf drei festen Webseiten suchen und im Spiel einlösen, höchstens fünf am Tag und jeden nur einmal (`codes.json`). Eigene Codes stehen unter `[codes]` in `eigene-config.toml`. Mit `automatisch = true` auch in `spielen.bat` (nicht im Standardlauf) |

Was im Spiel noch nicht freigeschaltet ist, überspringt der Bot. Im Bericht steht dann ⏭️.

Bei Stages probiert der Bot zuerst die eigene Aufstellung und kopiert danach empfohlene. Das überschreibt die eigene Aufstellung für diesen Modus.

Soll er nach jedem Sieg weiterkämpfen und bei der ersten Niederlage sofort aufhören, gehört das in `eigene-config.toml`:

    [kampf]
    bei_niederlage_aufhoeren = true

Mit `auto_battle = true` im selben Abschnitt tippt der Bot auf „Auto Battle“, sobald der Knopf freigeschaltet ist. Dann kämpft das Spiel selbst weiter, und der Bot schaut zu, bis es aufhört. Klickt währenddessen nicht ins Spiel, sonst fragt es, ob Auto Battle enden soll.

## Autonom laufen lassen

1. **Bericht einrichten (optional):** In Discord im gewünschten Kanal unter **Kanal bearbeiten > Integrationen > Webhooks** einen Webhook anlegen und die Adresse kopieren. Dann `discord-einrichten.bat` starten und sie einfügen. Die Adresse ist geheim: Wer sie kennt, kann in den Kanal schreiben. Sie wird nur in `discord.txt` gespeichert. `spielen.bat` meldet sich dann sofort mit Bild, wenn der Bot Hilfe braucht, und schickt am Ende einen kurzen Bericht.
2. **Ausprobieren:** BlueStacks schließen und `auto.bat` starten. Der Bot startet BlueStacks und das Spiel, erledigt alle Aufgaben, schickt den Bericht und schließt BlueStacks wieder.
3. **Täglich starten:** `zeitplan.bat` starten und eine Uhrzeit eingeben. Mit `aus` schaltet ihr den Zeitplan wieder ab.

Der PC muss dafür an und der Nutzer angemeldet sein. Aus dem Energiesparmodus weckt Windows ihn, wenn die Energieoptionen das erlauben. Verpasste Läufe holt Windows nach.

### Sanduhr am Tagesende

Die Sanduhr neben der Truhe lohnt sich am meisten kurz vor dem Tageswechsel, weil die Belohnung mit dem Fortschritt steigt. Der Tageswechsel ist um 0 Uhr UTC, bei uns also um 1 Uhr nachts, im Sommer um 2 Uhr.

`sanduhr-einrichten.bat` richtet dafür einen eigenen Lauf ein, vorgeschlagen ist 23:50 Uhr. Er benutzt die Sanduhr zweimal, holt die Quest-Belohnung ab und schickt den Bericht. Ändern lässt sich die Zahl mit `anzahl` unter `[sanduhr]`. Bestätigt wird nur, wenn das Spiel ausdrücklich nach einem kostenlosen Versuch fragt. Solange der Abendlauf eingerichtet ist, lässt `belohnungen` die Sanduhr in Ruhe. War der PC zur eingestellten Zeit aus, fällt der Lauf an dem Tag aus.

So hilft sich der Bot selbst:

- Er benutzt höchstens die Hälfte der Kerne und lässt anderen Programmen den Vortritt. Ändern lässt sich das unter `[leistung]`.
- Im Kampf schaltet er die höchste freigeschaltete Geschwindigkeit ein (x2 oder x4), aber nie während Auto Battle.
- Fehlgeschlagene Aufgaben versucht er am Ende noch einmal.
- Bricht die Verbindung zu BlueStacks ab, verbindet er sich bis zu zweimal neu und macht bei der offenen Aufgabe weiter.
- Nach vier Fehlern hintereinander oder nach `max_stunden` hört er auf und berichtet das.
- Er läuft nie doppelt und löscht eigene Fehlerbilder nach zwei Wochen.

Bei Fehlern schickt er bis zu drei Bildschirmfotos mit. Abschalten geht mit `bilder_senden = false`.

## Helden leveln

Alle Helden bekommen automatisch das Level des schwächsten der fünf Haupthelden in der Resonating Hall. Der Bot levelt deshalb alle fünf gemeinsam. Er verbraucht dabei Gold, Erfahrung und Essenz, bis nichts mehr geht. Wer sparen will, lässt `leveln` in `eigene-config.toml` aus der Liste `aufgaben` weg.

Reicht es nicht mehr für alle, levelt er einzeln weiter, den niedrigsten zuerst. Noch vor dem Leveln holt er die am weitesten aufgestiegenen Helden unter die fünf Haupthelden. Dafür braucht er einen `helden_scan`. Abschalten: `haupthelden_tauschen = false` unter `[helden]`.

Nicht automatisch: exklusive Ausrüstung und Schmieden.

## Abgleich mit aktuellen Guides

Nach jedem Lauf, aber höchstens einmal am Tag, lädt der Bot die Rangliste von [gacha.gg](https://www.gacha.gg/afk-journey/tier-list) und schreibt `guide.txt`: eure Helden nach Wichtigkeit sortiert, mit allen Auf- und Abstiegen seit der letzten Änderung. Sofort geht es mit `guide.bat`, auch ohne BlueStacks.

### Eigene Helden

`helden-scannen.bat` liest eure Helden aus dem Spiel: Name, Aufstieg und EX-Stufe. Der Bot blättert dafür in der Resonating Hall durch alle Helden, das dauert einige Minuten. Er tippt dabei nur auf „weiter“ und gibt nichts aus. Im Standardlauf wiederholt er das alle sieben Tage. Fehlt der Scan oder ist er älter, macht er ihn auch vor Aufgaben wie `story` oder `arena` von selbst. Abschalten: `automatisch_scannen = false` unter `[helden]`. Das Ergebnis steht in `helden.json`.

Schaut nach dem ersten Scan in `guide.txt`, ob Aufstieg und EX-Stufe stimmen. Falsches korrigiert ihr in `eigene-config.toml`, diese Angaben haben Vorrang:

    [guide]
    helden = [
      "Rolan, Supreme+, EX10",
      "Gunnar, Mythic+, EX5",
    ]

Dann steht in `guide.txt` auch ein Investitionsplan: das Ziel je Held, die restlichen Kopien, Eicheln und Essenzen und die Reihenfolge der nächsten Schritte.

Der Plan richtet sich nach der Spielphase. Der Bot erkennt sie an der Zahl eurer Helden auf Supreme+, mit `phase` in `eigene-config.toml` legt ihr sie selbst fest.

| Phase | Erkannt an | Strategie |
|---|---|---|
| Early Game | weniger als 5 auf Supreme+ | ein Team aus fünf Helden: alle auf Mythic+, dann auf Supreme+, EX+10 |
| Mid Game | 5 bis 24 auf Supreme+ | in die Breite: S und A auf Supreme+ und EX+15, B erst auf Mythic+ und EX+10, dann Supreme+ |
| Late Game | ab 25 auf Supreme+ | S und A auf Supreme+, dann Paragon, und bis EX+25; B auf Supreme+ und EX+10 |

Seltene Fraktionen (Celestial, Hypogean, Dimensional) zählen schon ab Stufe B zu den wichtigen Helden. Stufe C lohnt sich höchstens bis EX+10, Stufe D gar nicht.

Die Grenze von 25 stammt aus dem Spiel, denn ab da gibt es Paragon. Die Grenze von 5 und die Ziele je Phase sind Faustregeln.

Täglich geladen wird nur die Einstufung der Helden. Kosten und Faustregeln stehen fest in `afkbot/invest.py` und müssen nach großen Spieländerungen geprüft werden. Die Reihenfolge lehnt sich an den Exclusive Equipment Guide von Yaphalla an, die Kosten stammen von Prydwen und gacha.gg. Nach dem Plan lässt der Bot auch Helden aufsteigen, siehe unten. Alles andere darin ist nur eine Empfehlung. Abschalten geht mit `aktiv = false`.

### Zielhelden

Oben in `guide.txt` stehen bis zu acht Zielhelden, auf die sich die Aufstiege richten. Der Bot nimmt zuerst eure Wünsche, dann das Guide-Team, dessen Helden bei euch am weitesten sind, und dazu wenige für Arena und AFK Stages. Erreicht einer Supreme+, rückt der nächste nach. Eigene Wünsche tragt ihr in `eigene-config.toml` ein:

```toml
[guide]
ziele = ["Rolan", "Gunnar"]
```

### Aufstiege

Unten in `guide.txt` steht, welchen Helden der Bot als Nächstes aufsteigen lassen würde. Jeder neue Vorschlag landet in `vorschlaege.csv`. Vergleicht ihn mit dem Spiel und tragt in der Spalte „Stimmt?“ ja oder nein ein.

`starten.bat aufstieg_vorschau` geht einen Schritt weiter: Der Bot aktualisiert den Guide, sucht den Helden im Spiel, prüft seinen Aufstieg noch einmal und öffnet das Aufstiegsfenster. Er liest es, speichert ein Bild und geht zurück. Dabei nennt er auch, ob er bestätigen würde und was dagegen spricht.

`starten.bat aufstieg` und `spielen.bat` bestätigen wirklich. **Ein Aufstieg lässt sich nicht zurücknehmen.** Der Bot öffnet alle Helden mit einem Ausrufezeichen und bestätigt nur, wenn der Aufstieg allein eigene Kopien kostet, im Fenster genau die erwartete Stufe und Zahl an Kopien steht und genug davon da sind. Kostet der Aufstieg noch etwas anderes, lässt er es. Danach prüft er, ob es geklappt hat. Ist das unklar, macht er keine weiteren, bis ihr nachgesehen und `aufstiege.json` gelöscht habt.

Mit `alle_mit_kopien = false` gilt zusätzlich: Der Guide muss den Aufstieg empfehlen und der Held bei S oder A stehen. Dann gibt es keinen Vorschlag und keinen Aufstieg, wenn etwas unklar ist, zum Beispiel:

- Der Helden-Scan fehlt, ist unvollständig oder älter als sieben Tage.
- Bei einem wichtigen Helden wurde der Aufstieg nicht gelesen. Für den Vorschlag in `guide.txt` sind zwei gleiche Scans hintereinander nötig, beim Aufsteigen liest der Bot die Stufe direkt im Spiel nach.
- `eigene-config.toml` und Scan widersprechen sich.
- Die Rangliste ließ sich seit drei Tagen nicht laden oder ist selbst über 60 Tage alt.

## Schutz vor Ausgaben

- **Popups:** Der Bot bestätigt nur bekannte, harmlose Rückfragen, zum Beispiel „Your formation is incomplete“. Beim Kopieren einer Aufstellung und bei Netzwerkfehlern im Kampf bestätigt er auch dazu passende Popups, wenn er sie vollständig lesen kann. Steht eine Zahl, die ein Preis sein könnte, oder ein Symbol wie ein Diamant dabei, lehnt er auch bekannte Fragen ab. Von unbekannten speichert er ein Bild.
- **Feste Punkte:** Wo der Bot auf eine feste Stelle statt auf einen gelesenen Knopf tippt, prüft er vorher, ob der erwartete Bildschirm offen ist. In der Nähe eines Preisschilds tippt er nicht. Ausgenommen sind die Menüleiste und das Blättern beim Helden-Scan. Bei den Klassensymbolen der Ausrüstung und auf dem Startbildschirm prüft er nur auf Preisschilder.

Das senkt das Risiko, ist aber keine Garantie. Ein zusätzlicher Schutz ist, Käufe im Google Play Store auf dem Emulator mit Passwort zu sichern.

## Wenn etwas nicht klappt

Bei Fehlern speichert der Bot ein Bildschirmfoto und die erkannten Texte im Ordner `debug`. Dort sieht man meist sofort, welcher Knopf anders heißt oder woanders liegt. Auf den Bildern kann der Spielername stehen, also vor dem Weitergeben kurz ansehen.

- **Allein spielen lassen:** `spielen.bat` startet BlueStacks und das Spiel und geht immer wieder denselben Ablauf durch: Belohnungen und Beschwören, Story, AFK Stages, Türme, Arena und Dream Realm, dann leveln und ausrüsten. Geht nichts mehr, sucht er Truhen auf der Karte. Findet er auch dort nichts, hört er auf. Ist die Hauptquest noch zeitgesperrt, merkt er sich in `spielstand.json`, wann sie weitergeht. Du kannst ihn jederzeit beenden, indem du das Fenster schließt. Wer ein Limit möchte, setzt `max_minuten` unter `[spielen]`. In `spielbericht.txt` steht nach jedem Schritt, was allein klappte und wo er Hilfe brauchte. Alle drei Stunden kommt ein Zwischenstand auf Discord.
- **Einen Bildschirm zeigen:** `bild.bat` speichert den aktuellen Bildschirm im Ordner `debug`.
- **Kein passender Emulator gefunden:** Die Adresse aus BlueStacks (**Einstellungen > Erweitert**) in `eigene-config.toml` unter `[geraet]` als `adresse` eintragen.
- **Harmloses Popup wird abgelehnt:** Seinen Text in `afkbot/bot.py` bei `HARMLESS` ergänzen.

## Testrunde

`testrunde.bat` führt durch die offenen Tests: Es sagt, welcher Bildschirm gebraucht wird, liest ihn aus und startet einzelne Aufgaben. Jeder Schritt lässt sich überspringen. Das Ergebnis steht in `testbericht.txt`, auch wenn ihr mittendrin aufhört.

Aus dem Bericht entfernt es den eingegebenen Spieler- und Gildennamen, lange Nummern und den Windows-Benutzernamen. Namen anderer Spieler kennt es nicht, also vor dem Weitergeben kurz durchlesen.

## Aufbau

- `afkbot/device.py`: Verbindung zu BlueStacks
- `afkbot/vision.py`: Texte und Popups erkennen
- `afkbot/bot.py`: Tippen, Navigation, Popups
- `afkbot/guide/`: Abgleich mit der Rangliste (`web.py` lädt, `store.py` speichert, `report.py` schreibt den Text, `advisor.py` schlägt den nächsten Aufstieg vor)
- `afkbot/invest.py`: Kosten und Faustregeln für den Investitionsplan
- `afkbot/testround.py`: geführte Testrunde mit Bericht
- `afkbot/auto.py`: unbeaufsichtigter Lauf
- `afkbot/runner.py`: Ablauf, Wiederholungen, Neuverbindung
- `afkbot/bluestacks.py`, `schedule.py`, `discord.py`: Start, Zeitplan, Bericht
- `afkbot/tasks/`: die Aufgaben

Eine neue Aufgabe ist eine Funktion `def name(bot)`, die in `afkbot/tasks/__init__.py` eingetragen wird.

Tests und Prüfung, sie laufen gegen ein simuliertes Spiel und auf GitHub bei jedem Hochladen von selbst:

    pip install -r requirements-dev.txt
    python -m pytest
    ruff check .
    ruff format .

Für die Arbeit mit Claude: `CLAUDE.md` enthält die Projektregeln, `AUSTAUSCH.md` die Absprachen.

## Dank

Die Menüwege und Bildschirmpositionen orientieren sich an [AdbAutoPlayer](https://github.com/AdbAutoPlayer/AdbAutoPlayer) (MIT-Lizenz).
