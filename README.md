# MissionChief – Bot für das Leitstellenspiel

Automatisiert [leitstellenspiel.de](https://www.leitstellenspiel.de) mit Selenium:

- **Einsätze abarbeiten** – rote Einsätze zuerst; was fehlt, wird schon nachalarmiert, während andere noch anfahren. Was unterwegs ist, zählt mit, damit nichts doppelt fährt
- **MANV** – ab fünf Patienten fliegen zusätzlich bis zu drei RTH mit; drei bleiben immer für Patienten frei, die einen anfordern. LNA und OrgL fahren mit dem ersten Alarm mit, sobald fünf bzw. zehn Patienten möglich sind
- **Geplante Einsätze** – Fahrzeuge fahren erst eine halbe Stunde vor Beginn los und sind bis dahin für andere Einsätze frei
- **Sprechwünsche** – Patienten ins Krankenhaus, Gefangene in die Zelle
- **Event-Objekte** einsammeln (z. B. saisonale Sonderobjekte)
- **Fahrzeugmangel messen** – wie viele Fahrzeuge einer Art gleichzeitig gefehlt haben. Bei Event- und Verbandseinsätzen zählt nur, was dir für einen einzelnen solchen Einsatz fehlt, und nur, wenn mindestens zwei es brauchen
- **Ausbildung & Ausbau** – Lehrgänge für fehlendes Fachpersonal, Klassenräume/Schulen nach Bedarf, Personalwerbung; Neubauten nur rund um den eigenen Kern
- **Neue Wachen** – an echten Standorten rund um das eigene Gebiet, mit Tageslimit und Credit-Reserve, nie mit Coins
- **Krankenhäuser** – mehr Betten für volle Häuser und fehlende Fachrichtungen, höchstens drei Ausbauten am Tag, bei Bettenmangel bis zu zwölf; sind alle voll ausgebaut und belegt, höchstens ein neues pro Tag
- **Verbandseinsätze** – ein fester Anteil (jeder dritte Platz pro Durchlauf, bis zu 10 % jeder Fahrzeugart) hilft immer im Verband, dazu alles, was eigene Einsätze nach den letzten drei Tagen nicht brauchen. Was andere Spieler schon hingeschickt haben, wird angerechnet. Jeder Verbandseinsatz bekommt mindestens ein Fahrzeug (im Zweifel ein LF), denn nur wer beteiligt ist, verdient mit; von selten gebrauchten Fahrzeugen bleiben nur so viele zurück, wie eigene Einsätze zuletzt wirklich brauchten (Schalter im Dashboard)
- **Im Verband teilen** – per Schalter im Dashboard
- **Selbstheilung** – meldet sich nach Browserabsturz, Abmeldung oder Verbindungsverlust neu an
- **Neues im Spiel** – was der Bot nicht kennt (Fahrzeuge, Personal, Material, Patientenwünsche, Gebäude, Erweiterungen), steht als Fehler im Dashboard. der Bot prüft selbst, ob es nach einem Update behoben ist
- **Fehler melden** – Programmfehler, abgelehnte Aktionen und Einsätze, die ohne erkennbaren Grund liegen bleiben, sammelt das Dashboard unter „Fehler“. Ein Klick öffnet eine fertige Meldung für GitHub mit Fehlerstelle, letzten Protokollzeilen und einer Kennung (z. B. F-3a9c1e), die bei allen Nutzern gleich ist. Zugangsdaten werden entfernt, abgeschickt wird nichts von selbst
- **Updates** – prüft beim Start und dann einmal am Tag GitHub; ein Klick im Dashboard installiert die neue Version und startet den Bot neu. Bei einer neuen Versionsnummer erscheint eine Windows-Benachrichtigung
- **Live-Dashboard** – öffnet sich beim Start unter <http://127.0.0.1:8765/>

## Installieren

1. [Google Chrome](https://www.google.com/chrome/) installieren, damit spielt der Bot im Hintergrund.
2. Unter [Releases](https://github.com/jeckersberger/leitstelle-autopilot/releases/latest) die Datei
   `Leitstelle-Autopilot-Setup-….exe` herunterladen und starten (Windows 10 oder 11, keine Administratorrechte nötig).
   Windows warnt vor einem unbekannten Herausgeber, weil die Datei nicht signiert ist: „Weitere Informationen“,
   dann „Trotzdem ausführen“.
3. Im Fenster mit dem eigenen Spielkonto anmelden.

Der Ausbau wird anfangs nur geplant; soll der Bot wirklich bauen und kaufen, im Dashboard „Ausbau nur planen“
ausschalten. Das Konto lässt sich dort über „Konto wechseln“ ändern. Neue Versionen meldet der Bot selbst, ein Klick
im Dashboard installiert sie.

Einstellungen, Zugangsdaten und alles Gelernte liegen in `%LOCALAPPDATA%\Leitstelle Autopilot` und bleiben bei
Updates erhalten. Entfernt wird das Programm über „Installierte Apps“ in Windows.

## Starten und beenden

Ein Doppelklick auf das Symbol „Leitstelle Autopilot“ startet den Bot und öffnet das Dashboard in seinem Fenster.

Das Fenster zu schließen beendet den Bot **nicht**; ein erneuter Doppelklick holt es zurück. Beendet wird er unten im
Dashboard mit „Bot beenden“, dabei schließt sich auch das Fenster. Die Ausgaben stehen in `runtime/bot.log`.

## Wo der Bot baut

Die Karte im Dashboard zeigt drei Bereiche:

- **Kern** – hier stehen die eigenen Wachen am dichtesten.
- **Randzone** – so weit um den Kern herum wird gebaut. Die Breite (2 bis 30 km) stellt ein Regler ein.
- **Nächster Streifen** – ist die Randzone voll, gibt der Bot von selbst einen weiteren Streifen frei (bis 60 km) und
  kennzeichnet ihn in der Karte und im Protokoll.

Der Kern bleibt, wie er war, als die Breite eingestellt wurde. Grüne Punkte sind Wachen, die der Bot noch baut. Die
Standorte echter Wachen lädt er für das eigene Spielgebiet von OpenStreetMap, das klappt also überall in Deutschland.

## Was der Bot dazulernt

- **Einsätze** – mitgeliefert wird ein Startwissen. Jeder Nutzer bekommt daraus eine eigene Liste, die der Bot ergänzt
  und nach spätestens 30 Tagen auf der Hilfe-Seite des Spiels neu nachliest.
- **Fahrzeuge** – einmal am Tag lädt er die aktuelle Fahrzeugliste, neue Typen kennt er dann ohne Update.
- **Wachen** – neue Wachenarten des Spiels baut er mit, sobald es ein passendes Fahrzeug ohne Lehrgang gibt; die Liste
  der echten Wachen erneuert er alle 60 Tage.

## Kleine Accounts

Mit weniger als 10 Wachen ist der Bot in der Aufbauphase: Er füllt freie Stellplätze, erhöht günstige Stufen und spart auf
Feuer-, Polizei- und Rettungswachen in der Nähe. Sonderwachen und Spezialausbauten kommen erst danach. Bis 50 Wachen darf er
Erspartes ausgeben (die Reserve bleibt) und kauft nur für eigene Einsätze, ab dann gilt der eingestellte Gewinnanteil.

## Aus dem Quellcode starten

Für alle, die am Bot mitarbeiten. Nötig sind [Python](https://www.python.org/downloads/) ab 3.10 und
[Git](https://git-scm.com/downloads/win):

```powershell
git clone https://github.com/jeckersberger/leitstelle-autopilot.git
cd leitstelle-autopilot
pip install -r requirements.txt
python Leitstelle.pyw --verknuepfung
```

Der letzte Befehl legt ein Desktop-Symbol an. Einstellungen und Laufdaten liegen dann im Projektordner, Updates kommen
über Git (deshalb nicht als ZIP herunterladen).

Im Terminal geht es weiterhin so (beenden mit Strg+C):

```powershell
python main.py
```

Nur das Dashboard (zeigt die letzten Läufe, ohne Bot):

```powershell
python -m missionchief.dashboard
```

## Mehrere Accounts

Bis zu 3 Accounts können gleichzeitig laufen. Oben im Dashboard legst du mit „Account hinzufügen“ einen weiteren an und
wechselst mit einem Klick zwischen ihnen. Jeder Account hat einen eigenen Bot mit eigenen Zugangsdaten, Schaltern, Baugebiet,
Reserve und Statistik. Ein neuer Account plant den Ausbau zuerst nur, bis du „Ausbau nur planen“ ausschaltest.

- „Bot beenden“ beendet nur den angezeigten Account, „Alle Bots beenden“ alle. „Account entfernen“ löscht Zugangsdaten und
  Verlauf eines weiteren Accounts von diesem PC.
- Jeder Account braucht einen eigenen, unsichtbaren Browser und damit etwa 0,5 bis 1 GB Arbeitsspeicher.
- Die Daten der weiteren Accounts liegen in `accounts/2` und `accounts/3`, neben `config` und `runtime` des ersten.
- Lies vorher in den Regeln des Spiels nach, ob mehrere Accounts erlaubt sind.

## Wichtige Einstellungen (`config/config.ini`)

| Schlüssel | Bedeutung |
|---|---|
| `mission_batch_amount` | Einsätze pro Durchlauf |
| `parallel_browsers` | Tempo (Vorgabe 3): doppelt so viele Einsätze werden gleichzeitig bearbeitet, ohne zusätzliche Browser |
| `upgrade_bot` | Ausbildung/Ausbau an (1) oder aus (0) |
| `verband_alert` | 1 = eigene Einsätze im Verband teilen; der Schalter „Im Verband teilen“ im Dashboard geht vor |
| `dry_run` | 1 = Probelauf: Ausbau wird nur geplant und im Dashboard angezeigt, nichts gekauft |
| `credit_reserve` | Diese Credits werden nie ausgegeben (Vorgabe 50.000); die „Reserve“ im Dashboard geht vor. Außerdem bleibt von jedem Tag ein Gewinnanteil übrig (Vorgabe 10 % der Einnahmen, Regler im Dashboard), deine eigenen Käufe zählen mit |
| `upgrade_interval_minutes` | Wie oft Ausbildung/Ausbau geprüft wird |
| `headless_mode` | Browser unsichtbar |
| `dashboard`, `dashboard_port`, `dashboard_open` | Live-Dashboard |

Mit der Umgebungsvariable `MAX_RUNTIME_SECONDS` stoppt der Bot nach der angegebenen Zeit (für Testläufe).

## Aufbau

```
Leitstelle.pyw           Start per Doppelklick
main.py                  Login und Hauptschleife
missionchief/
  mission_manager.py     Einsatzliste lesen, priorisieren
  mission.py             einen Einsatz prüfen und alarmieren
  unknown.py             meldet, was das Spiel verlangt und der Bot nicht kennt
  problems.py            hält Fehler fest, die der Bot selbst übersteht
  capacity.py            Bedarf an Wasser, Pumpen, Personal
  fleet.py               freie Fahrzeuge, Einsatzdaten des Spiels
  recall.py              knappe Fahrzeuge zurückrufen
  no_crew.py             Fahrzeuge erkennen, die nie ausrücken
  alliance_share.py      Einsätze im Verband teilen
  alliance_missions.py   was der Verband abbekommen darf
  planned.py             geplante Einsätze: wann die Fahrzeuge losfahren
  own_use.py             wie viele Fahrzeuge eigene Einsätze gleichzeitig brauchen
  browser.py             startet Chrome sparsam (ohne Bilder, Karten und fremde Server)
  workers.py             mehrere Einsätze gleichzeitig bearbeiten
  mission_list.py        Liste der offenen Einsätze lesen
  direct_page.py         Einsatzseiten ohne Browser lesen und alarmieren
  utils.py               Seitenhelfer, Fahrzeuge anhaken und alarmieren
  needs.py               Bedarfstexte in Fahrzeugtypen übersetzen
  prisoners.py           Gefangene in die Zelle bringen
  alerts.py              Patientenbedarf (RTW, NEF, LNA, OrgL)
  vehicle_manager.py     Fahrzeugnamen -> Fahrzeugtyp-IDs
  mission_info.py        Einsatzanforderungen aus der Hilfe-Seite
  sprechwunsch.py        Sprechwünsche (Status 5)
  shortage_tracker.py    gemessener Fahrzeugmangel
  alliance_needs.py      Fahrzeugarten, die für Event- und Verbandseinsätze fehlen
  training_manager.py    Lehrgänge, Klassenräume, Schulen, Personalwerbung
  course_data.py         welche Lehrgänge es für wen gibt, liest Schul- und Personalseiten
  special_vehicles.py    Sonderfahrzeuge: erst Besatzung ausbilden, dann kaufen
  vehicle_buyer.py       Fahrzeugkauf nach gemessenem Mangel, nur mit freier Besatzung
  classroom_fill.py      freie Klassenräume nutzen
  vehicle_choice.py      welcher von mehreren passenden Fahrzeugtypen fährt oder gekauft wird
  course_fill.py         freie Plätze in Lehrgängen mit überzähligem Personal füllen
  staff.py               Personalliste einer Wache
  station_builder.py     neue Wachen bauen und ausstatten
  station_upgrades.py    Erweiterungen und Ausbaustufen
  hospital_upgrades.py   Betten und Fachrichtungen der Krankenhäuser
  placement.py           Standortwahl für Neubauten
  build_zone.py          Kern, Randzone und ihre Erweiterung
  real_stations.py       echte Wachen der eigenen Region (OpenStreetMap)
  area_map.py            Daten für die Karte im Dashboard
  vehicle_data.py        aktuelle Fahrzeugliste
  rewards.py             Login-Bonus, Adventskalender, Aufgaben
  session.py             Login, Selbstheilung, nur ein Bot gleichzeitig
  updater.py             Update-Prüfung über GitHub, Installation auf Knopfdruck
  releases.py            Updates der installierten Anwendung
  notify.py, version.py  Windows-Benachrichtigung, Versionsnummer
  account.py             Zugangsdaten, Anmeldung über das Dashboard
  accounts.py            mehrere Accounts: Ordner, Ports, Starten und Beenden
  launcher.py            Start als Anwendung, Fenster, Desktop-Symbol
  control.py             Schalter des Dashboards
  game_api.py            JSON-Schnittstellen des Spiels im eingeloggten Browser
  balance.py             Gewinn heute (Finanzseite des Spiels)
  activity.py            Aktivitätslog und Live-Status
  dashboard.py, web/     lokales Dashboard
  paths.py               alle Dateipfade
data/                    Startwissen (Fahrzeugtypen, Einsatzanforderungen)
installer/               baut die Setup-Datei (PyInstaller, Inno Setup)
runtime/                 entsteht beim Laufen (Log, Status), nicht versioniert
config/                  server.ini und Konfigurationsvorlage
tests/                   Offline-Tests ohne Browser
```

## Tests und Setup-Datei

```powershell
python -m unittest discover -s tests -t .
```

Die Setup-Datei baut GitHub selbst, sobald eine Markierung wie `v2.1.0` hochgeladen wird
(`.github/workflows/release.yml`). Von Hand, mit `pyinstaller` und Inno Setup 6:

```powershell
python installer/build.py
```

Kartendaten: © [OpenStreetMap-Mitwirkende](https://www.openstreetmap.org/copyright), ODbL.
Fahrzeugliste: [LSS-Manager](https://www.lss-manager.de).
