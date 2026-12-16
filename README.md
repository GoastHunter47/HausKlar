![HausKlar](app/static/marke/hausklar-logo-hell.svg)


<p align="center"></p>

HausKlar ist eine selbst gehostete Webanwendung für private Vermieterinnen und Vermieter
sowie kleine Hausverwaltungen. Sie bündelt alles, was für die Verwaltung vermieteter
Wohnungen und die jährliche Betriebskostenabrechnung gebraucht wird, an einem Ort:
übersichtlich, im eigenen Netzwerk und ohne Cloud-Abo.

## Wofür ist HausKlar gedacht?

Wer ein paar Wohnungen oder Häuser vermietet, kennt das: Verträge in Ordnern,
Zählerstände auf Zetteln, Belege im Schuhkarton und einmal im Jahr eine mühsame
Nebenkostenabrechnung in einer Tabellenkalkulation. HausKlar ersetzt das durch eine
strukturierte Datenbasis, aus der die Abrechnung nachvollziehbar entsteht.

## Funktionen

- **Immobilien und Einheiten:** Objekte mit Wohnungen bzw. Einheiten anlegen, auch
  Wohnungseigentum (WEG) mit Miteigentumsanteilen; optional mit eigenem Icon je Immobilie.
- **Mieter und Verträge:** Mietverhältnisse mit Laufzeiten, Mieterwechseln und
  Vorauszahlungen verwalten.
- **Mietkonto und offene Posten:** Zahlungen erfassen und sehen, was offen ist.
- **Belege:** Kostenbelege erfassen und die Originaldatei (z. B. PDF oder Foto) anhängen.
- **Zähler und Ablesungen:** Verbrauchszähler führen, Ablesungen erfassen, Zählertausch
  berücksichtigen.
- **Umlageschlüssel:** gängige Schlüssel (Fläche, Personen, Einheiten, Verbrauch,
  Miteigentumsanteile) sowie eigene Schlüssel.
- **Nebenkostenabrechnung:** Gesamt- und Einzelabrechnungen je Mietpartei mit
  Plausibilitätsprüfung, PDF-Ausgabe, Festschreiben und Archivierung abgeschlossener Jahre.
- **Mehrere Benutzer:** Anmeldung mit eigener Benutzerverwaltung.
- **Bedienung:** responsives Layout für Desktop und Smartphone, heller und dunkler Modus.

> **Hinweis:** HausKlar unterstützt bei der Erstellung von Abrechnungen, ersetzt aber
> keine Rechts- oder Steuerberatung. Abrechnungen vor dem Versand bitte prüfen.

## Technik

Flask (Python), SQLite und Docker Compose. Alle Daten (Datenbank, Belege, Icons) liegen
lokal im Ordner `data/`; nichts wird an Dritte übertragen.

Voraussetzungen: Linux-VM, Git, Python 3 und Docker Engine mit Compose-Plugin.

## Installation
Ausführliche Betriebsanleitung: [docs/BETRIEB.md](docs/BETRIEB.md)

```bash
git clone https://github.com/GoastHunter47/HausKlar
cd HausKlar
cp .env.example .env
chmod 600 .env
python3 - <<'SETUP'
from pathlib import Path
import secrets
p=Path('.env');p.write_text(p.read_text().replace('CHANGE-ME',secrets.token_urlsafe(48)))
SETUP
mkdir -p data
sudo chown 10001:10001 data
sudo chmod 700 data
docker compose build
docker compose up -d --wait
```

Öffnen: http://127.0.0.1:8080/. Falls die Anwendung eine Ersteinrichtung anbietet,
diese vor Freigabe des Zugangs abschließen. Für Netzwerkzugriff BIND_ADDRESS und
APP_PORT bewusst in .env setzen; bei Internetzugriff einen HTTPS-Reverse-Proxy
vorschalten. Zugangsdaten und Datenbank gehören ausschließlich in lokale .env
und data/. Der Sitzungs-/CSRF-Schlüssel APP_SECRET_KEY muss bei Updates erhalten
bleiben. APP_DATABASE bezeichnet den Containerpfad /data/app.db.

## Tests

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt -r requirements-dev.txt
.venv/bin/python -m pytest -q tests
```

## Sicherung und Update

Während dieser Schritte ist die Anwendung angehalten. Vorherigen Commit mit
`git rev-parse HEAD` notieren. Einen einzelnen Container/Image-Tausch führt
Compose aus; Daten und Geheimnis bleiben außerhalb des Images.

```bash
docker image tag "$(docker compose images -q app)" immobilienverwaltung:rollback
docker compose stop app
sudo python3 ops/backup.py
# Den ausgegebenen Sicherungsordner für den nächsten Befehl merken.
git pull --ff-only
APP_IMAGE=immobilienverwaltung:local docker compose build --pull
sudo python3 ops/check-migration.py --backup backups/DEINE-SICHERUNG --image immobilienverwaltung:local --rollback-image immobilienverwaltung:rollback
APP_IMAGE=immobilienverwaltung:local docker compose up -d --wait
docker compose ps
```

Die Migrationsprüfung startet neue und alte Version nacheinander an einer
isolierten Datenbankkopie, prüft Integrität, vorhandene Werte und den HTTP-
Einstieg einschließlich lokaler Login-Weiterleitungen. Die Produktion wird dabei
nicht verändert. Bei einem Fehler nicht auf die neue Version umschalten.

## Rückkehr

```bash
APP_IMAGE=immobilienverwaltung:rollback docker compose up -d --no-build --wait
```

Die Image-Rückkehr setzt die Datenbank nicht zurück. Nur wenn die Prüfung des
Rückkehr-Images mit der migrierten Datenbank bestanden ist, diesen Weg verwenden.
Andernfalls Anwendung angehalten lassen und die vollständige frische Sicherung
bewusst wiederherstellen. Eine Datenbankrücksicherung verwirft spätere Änderungen.
Für dauerhaften Rückkehrbetrieb APP_IMAGE in .env auf immobilienverwaltung:rollback setzen.
Vor dem nächsten Update APP_IMAGE wieder auf immobilienverwaltung:local setzen.
Ein notierter früherer Git-Commit kann zusätzlich mit `git switch --detach COMMIT`
für eine Reproduktion ausgecheckt werden; .env, data/ und backups/ bleiben lokal.

## Betrieb

`docker compose logs --tail 100 app` zeigt Anwendungsfehler. `docker compose ps`
zeigt den Healthcheck. Plattenplatz und Sicherungen regelmäßig prüfen. Backups
enthalten vertrauliche Daten und den Sitzungs-Schlüssel; geschützt und zusätzlich
außerhalb der VM aufbewahren. Beispielkonfigurationen sind keine echten Zugänge.
