# HausKlar – Installation und Betrieb

Selbst gehostete Immobilienverwaltung und Nebenkostenabrechnung (Flask, SQLite, Docker)

Dieses Repository enthält einen eigenständig installierbaren Anwendungsstand.
Voraussetzungen: Linux-VM, Git, Python 3 und Docker Engine mit Compose-Plugin.

## Installation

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

## Version und Updateprüfung

Dieser Export hat Version **1.23.5** (v1.23.5).
Die Version steht in VERSION, release.json und im OCI-Image-Label org.opencontainers.image.version.
Das GitHub-Release verweist auf den bestätigten öffentlichen Export-Commit.

```bash
docker compose exec -T app python /app/ops/check-update.py
```

Die Prüfung meldet installed_version, latest_version und update_available als JSON.
Sie installiert nichts und benötigt bei öffentlichen Repositories keinen Token.
Netzfehler, Rate-Limits und fehlende öffentliche Releases werden als unbekannt gemeldet;
sie bedeuten nicht, dass die Installation aktuell ist. Für regelmäßige Meldungen den
Befehl über die eigene Betriebsüberwachung ausführen. Eine bestehende GUI-Updateanzeige
muss GitHubs releases/latest und die installierte Anwendungsversion vergleichen.
Bereits gebaute Container erhalten diese Dateien erst nach einem erneuten Build/Update.
Ein GitHub-Release veröffentlicht kein fertiges Registry-Image. Für lokal gebaute Images
weiterhin git pull, Build, Sicherung und Migration gemäß Anleitung ausführen.
