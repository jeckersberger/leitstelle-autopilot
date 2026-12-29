# Anweisungen für dieses Projekt

## Versionsnummern

Die Nummer steht nur in `missionchief/version.py` und hat die Form `HAUPT.NEBEN.FEHLER`, z. B. `2.1.0`.
Eine neue Nummer auf `main` löst bei allen Nutzern eine Windows-Benachrichtigung aus. Sie soll deshalb
sagen, was das Update für den Nutzer bedeutet.

| Stelle | Erhöhen, wenn … | Beispiel |
|---|---|---|
| HAUPT | der Nutzer selbst etwas tun muss, sonst läuft der Bot nicht oder anders als gewohnt (neue Pflichtangabe in `config.ini`, geänderte Einrichtung) | 2.4.1 → 3.0.0 |
| NEBEN | der Bot etwas Neues kann oder sich spürbar anders verhält (neue Funktion, neuer Schalter, andere Kaufregeln) | 2.0.3 → 2.1.0 |
| FEHLER | nur etwas repariert oder schneller wurde, auch neue Fahrzeugdaten | 2.1.0 → 2.1.1 |

Regeln:

1. Es zählt die größte Änderung seit der letzten Version auf `main`. Die Stellen rechts davon werden 0.
2. Pro Push auf `main` höchstens einmal erhöhen, nicht pro Commit. Was noch nicht auf `main` ist, hat noch
   keine eigene Nummer.
3. Nicht erhöhen, wenn sich für den Nutzer nichts ändert (README, Kommentare, Tests, Aufräumen).
4. Jede Stelle ist eine ganze Zahl: Nach 2.9.0 kommt 2.10.0, nicht 3.0.0. Nummern werden nie kleiner und
   nie doppelt vergeben.
5. Im Zweifel zwischen NEBEN und FEHLER: NEBEN.

Ablauf bei einer neuen Version:

1. Alle Tests laufen lassen: `python -m unittest discover -s tests -t .`
2. `VERSION` in `missionchief/version.py` erhöhen, im selben Push wie die Änderungen.
3. Der letzte Commit beginnt mit der Nummer und sagt auf Deutsch, was der Nutzer davon hat:
   `Version 2.1.0: Hilft jetzt auch bei Verbandseinsätzen`. Das Dashboard zeigt diese Commit-Titel an.
4. Den Commit mit `v2.1.0` markieren (`git tag v2.1.0`) und die Markierung mit hochladen. Erst dadurch baut GitHub die
   Setup-Datei und veröffentlicht das Release, aus dem sich installierte Bots aktualisieren.

Wann veröffentlichen (Wunsch des Nutzers vom 29.12.2026, ersetzt "alles sofort hochladen"):

- Neue Funktionen und Kleinigkeiten sammeln und höchstens einmal am Tag zusammen als eine Version veröffentlichen.
  Bis dahin nur lokal committen, ohne neue Nummer.
- Fehler, die den Bot stören, sofort veröffentlichen, nur die letzte Stelle erhöhen (z. B. 2.7.1). Gesammelte neue
  Funktionen gehen dabei nicht mit hinaus.
- Will der Nutzer etwas gleich haben, sofort veröffentlichen.
