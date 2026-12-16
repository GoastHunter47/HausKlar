# Betrieb von HausKlar auf einem eigenen Docker-Host

## Schnellstart

```bash
git clone <Repo-URL> immobilienverwaltung
cd immobilienverwaltung/deploy
docker compose up -d --build
```

Danach im Browser `http://<host>:8000/einrichtung` öffnen und den ersten
Benutzer anlegen. Eine `.env` ist nicht nötig; den geheimen Schlüssel legt die
App beim ersten Start selbst an.

Falls der Container wegen fehlender Schreibrechte auf `data` nicht startet
(Meldung „Permission denied“), den Ordner dem Container-Benutzer übergeben:
`sudo chown -R 10001:10001 data` und `docker compose up -d` wiederholen.

## Einstellungen (.env, optional)

Alle Einstellungen sind optional. Zum Ändern legen Sie in `deploy/` eine `.env` an:

```bash
cp .env.example .env     # dann .env bearbeiten
# oder nur eine Einstellung:
echo "APP_PORT=8080" > .env
```

Nach Änderungen genügt `docker compose up -d`.

| Variable | Bedeutung | Standard | Wann ändern |
| --- | --- | --- | --- |
| `APP_PORT` | Port auf dem Host | `8000` | wenn der Port belegt ist |
| `APP_BIND` | Adresse, an die der Port gebunden wird | `0.0.0.0` | `127.0.0.1` hinter einem Reverse-Proxy |
| `APP_SECRET_KEY` | Geheimer Schlüssel für Anmeldungen | nicht gesetzt (App erzeugt `data/secret_key`) | nur, wenn Sie den Schlüssel selbst vorgeben wollen |
| `APP_DATA_DIR` | Datenordner auf dem Host (wird nach `/data` eingebunden) | `./data` (neben der Compose-Datei) | z. B. `/opt/immobilienverwaltung/data` bei Dockhand/Portainer (Git-Stack); absoluter Pfad empfohlen |

## Geheimer Schlüssel

Der geheime Schlüssel signiert die Anmeldungen (Sitzungen). Ohne gesetztes
`APP_SECRET_KEY` erzeugt die App beim ersten Start einen zufälligen Schlüssel
und speichert ihn in `data/secret_key` (Rechte 0600); beide Gunicorn-Worker und
jeder spätere Start verwenden dieselbe Datei.

- Der Schlüssel wird mit `data/` gesichert und beim Umzug automatisch mitkopiert.
- Schützen Sie `data/` deshalb wie ein Passwort (Backups nicht frei zugänglich ablegen).
- Ein gesetztes `APP_SECRET_KEY` hat Vorrang vor der Datei.
- Ein neuer Schlüssel (Datei löschen und neu starten) beendet nur bestehende
  Anmeldungen; Daten und Passwörter bleiben gültig.

## Umstieg auf HausKlar (Dienst- und Image-Name geändert)

Der Compose-Dienst heißt jetzt `hausklar`, das Image `hausklar:lokal`.
Beim ersten Redeploy mit Docker Compose bzw. als Dockhand-/Portainer-Git-Stack
entsteht deshalb ein neuer Container `hausklar`. Der alte Container des Dienstes
`immobilienverwaltung` muss entfernt werden, sonst ist der Port doppelt belegt:

```bash
cd <Repo-Ordner>/deploy
docker compose up -d --build --remove-orphans
```

In Dockhand den alten Container stoppen und entfernen. Der Datenordner
(`APP_DATA_DIR`) bleibt derselbe, die Daten bleiben erhalten. Das alte Image
`immobilienverwaltung:lokal` kann danach gelöscht werden:
`docker image rm immobilienverwaltung:lokal`.

## Voraussetzungen

Diese Anleitung beschreibt, wie Sie HausKlar ohne die
Software Factory auf einem eigenen Docker-Host betreiben. Das Image wird auf
dem Host aus dem Repository gebaut; ein Registry-Upload ist nicht nötig.

Alle Daten (Datenbank `app.db` und Belegdateien im Ordner `belege/`) liegen
in einem einzigen Ordner `deploy/data`, der im Container als `/data` eingebunden
wird.

- Docker Engine mit Compose-Plugin (Prüfung: `docker compose version`)
- git
- Zugriff auf das Forgejo-Repository (URL und Zugangsdaten erhalten Sie vom Betreiber)

Der Container läuft nicht als root, sondern als Benutzer mit UID/GID `10001`.
Der Ordner `deploy/data` muss diesem Benutzer gehören (siehe unten).
Die Anwendung lauscht im Container auf Port 8000 (Gunicorn, 2 Worker).

## Frische Installation

```bash
git clone <URL-des-Forgejo-Repositorys> immobilienverwaltung
cd immobilienverwaltung/deploy

# Datenordner anlegen, dem Container-Benutzer (UID 10001) übergeben
mkdir data
sudo chown 10001:10001 data

# Bauen und starten (eine .env ist nicht nötig)
docker compose up -d --build

# Prüfen
docker compose ps
docker compose logs -f
```

Optionale Einstellungen siehe Abschnitt „Einstellungen (.env, optional)“.
Sobald `docker compose ps` den Zustand `healthy` zeigt, rufen Sie im Browser
`http://<Host>:8000/einrichtung` auf und legen den ersten Benutzer
(Administrator) an.

## Update

```bash
cd immobilienverwaltung/deploy

# 1. Backup (siehe Abschnitt Backup und Wiederherstellung)
docker compose stop
tar -czf ../data-backup-$(date +%F).tar.gz data
git rev-parse HEAD            # alten Stand notieren!

# 2. Neuen Stand holen
git fetch
git pull                      # oder: git checkout <Tag oder Commit>

# 3. Neu bauen und starten
docker compose up -d --build

# 4. Prüfen
docker compose ps
docker compose logs --tail=50
```

Melden Sie sich danach an und prüfen Sie Immobilien und Mietkonto.
Neue Tabellen werden beim Start per `CREATE TABLE IF NOT EXISTS` ergänzt;
vorhandene Daten bleiben erhalten.

### Rückweg

```bash
cd immobilienverwaltung/deploy
docker compose down
git checkout <alter Commit>
docker compose up -d --build
```

Falls die Datenbank durch das Update verändert wurde und der alte Stand damit
nicht läuft, stellen Sie zusätzlich das Backup wieder her (siehe unten).

## Umzug von einem bestehenden Server

1. Auf dem alten Server den Container stoppen, damit die SQLite-Datenbank
   konsistent ist (z. B. `docker stop <Containername>` oder
   `docker compose stop`). Der Datenordner liegt im Installationsordner
   der Anwendung unter `data/` (z. B. `<Installationsordner>/data`).
2. Den kompletten Datenordner (`app.db` und `belege/`) packen und übertragen:

   ```bash
   # auf dem alten Server
   cd <Installationsordner>
   tar -czf /tmp/data.tar.gz data
   scp /tmp/data.tar.gz <Benutzer>@<neuer-Host>:/tmp/

   # alternativ direkt mit rsync
   rsync -a data/ <Benutzer>@<neuer-Host>:~/immobilienverwaltung/deploy/data/
   ```
3. Auf dem neuen Host installieren (Abschnitt Frische Installation bis zum Anlegen
   von `data`), aber noch nicht starten. Dann Daten einspielen und Besitzrechte setzen:

   ```bash
   cd ~/immobilienverwaltung/deploy
   tar -xzf /tmp/data.tar.gz          # erzeugt ./data
   sudo chown -R 10001:10001 data
   docker compose up -d --build
   ```
4. Prüfliste:
   - Anmeldung mit dem bisherigen Benutzer funktioniert
   - Immobilien sind vollständig vorhanden
   - Mietkonto zeigt die erwarteten Werte
   - Belege lassen sich herunterladen

Der Schlüssel `data/secret_key` wird mit dem Datenordner mitkopiert. Hatte der
alte Server ein `APP_SECRET_KEY` gesetzt, übernehmen Sie den Wert entweder in
`.env` oder lassen ihn weg; dann erzeugt die App einen neuen Schlüssel. Ein
neuer Schlüssel beendet nur bestehende Anmeldungen; Daten und Passwörter bleiben gültig. Starten Sie den alten Container erst wieder, wenn Sie
den Umzug bewusst abbrechen, sonst entstehen zwei abweichende Datenstände.

## Backup und Wiederherstellung

Das Backup von `data/` enthält auch `secret_key`; bewahren Sie es wie ein
Passwort geschützt auf.

Variante 1: Container stoppen (sicherste Methode)

```bash
cd immobilienverwaltung/deploy
docker compose stop
tar -czf ~/backup-$(date +%F).tar.gz data
docker compose start
```

Variante 2: laufende Datenbank per `sqlite3 .backup` sichern, Belege kopieren

```bash
mkdir -p ~/backup-$(date +%F)
sqlite3 data/app.db ".backup '$HOME/backup-$(date +%F)/app.db'"
cp -a data/belege ~/backup-$(date +%F)/
```

Wiederherstellen:

```bash
cd immobilienverwaltung/deploy
docker compose down
mv data data.defekt
tar -xzf ~/backup-<Datum>.tar.gz     # erzeugt ./data
sudo chown -R 10001:10001 data
docker compose up -d
```

## Betrieb mit Dockhand oder Portainer (Git-Stack)

So betreiben Sie die Anwendung auf einem fernen Docker-Host vollständig über die
Oberfläche von Dockhand als Git-Stack aus dem privaten Forgejo-Repository. Alle
Werte in spitzen Klammern sind Platzhalter.

1. **Zugangstoken anlegen:** In Forgejo unter Einstellungen → Anwendungen einen
   Zugangstoken erzeugen, nur mit Leserecht auf Repositories (`read:repository`).
   Den Token nirgends im Repository ablegen.
2. **Zugangsdaten und Repository in Dockhand hinterlegen:** Unter Settings → Git
   HTTPS-Zugangsdaten anlegen (Benutzername `<forgejo-benutzer>` + Token) und das
   Repository eintragen (URL `https://<forgejo-host>/<benutzer>/immobilienverwaltung.git`,
   Branch `main`). Alternativ kann ein SSH-Schlüssel (Deploy-Key) verwendet werden.
3. **Stack anlegen:** Stacks → New stack → Git. Compose file path:
   `deploy/docker-compose.yml`. Context directory: `.` (Repo-Wurzel). Das ist nötig,
   weil der Build-Kontext in der Compose-Datei `..` ist; sonst erscheint der Fehler
   `open Dockerfile: no such file or directory`. „Build images on deploy“ aktivieren.
4. **Datenordner festlegen:** Auf dem Docker-Host den Ordner anlegen und dem
   Container-Benutzer übergeben, z. B.
   `sudo mkdir -p /opt/immobilienverwaltung/data && sudo chown -R 10001:10001 /opt/immobilienverwaltung/data`.
   Im Stack unter Environment variable overrides `APP_DATA_DIR=/opt/immobilienverwaltung/data`
   setzen (absoluter Host-Pfad). Ohne diese Variable landen die Daten in `./data`
   im von Dockhand geklonten Repo-Ordner, den ein Update ersetzen kann. Optional
   lassen sich dort auch `APP_PORT`, `APP_BIND` und `APP_SECRET_KEY` setzen.
5. **Updates:** Änderungen in Forgejo auf `main` bringen, dann im Stack Sync bzw.
   Redeploy mit Build ausführen. Die Daten in `APP_DATA_DIR` bleiben erhalten.
   Vorher ein Backup anlegen.
6. **Backup:** Sichern Sie den Ordner `APP_DATA_DIR` (enthält Datenbank, Belege und
   `secret_key`; geschützt aufbewahren). Am sichersten bei gestopptem Stack.
7. **Umzug vorhandener Daten:** Stack stoppen, den bisherigen Ordner `data` kopieren
   (`sudo cp -a <alter-pfad>/data/. /opt/immobilienverwaltung/data/`), Besitzer auf
   `10001:10001` setzen, `APP_DATA_DIR` setzen und den Stack starten. Danach
   Anmeldung und Immobilien prüfen.
8. **Portainer:** Funktioniert analog (Stacks → Add stack → Repository: Repository-URL,
   Compose-Pfad `deploy/docker-compose.yml`, Authentifizierung mit Benutzername und
   Token, Umgebungsvariable `APP_DATA_DIR`, „Re-pull image and redeploy“ bzw. Build).
   Die Menünamen können je nach Version abweichen.

## Reverse-Proxy und HTTPS

Für HTTPS verwenden Sie einen vorhandenen Reverse-Proxy. Binden Sie die App
dann nur lokal: in `.env` `APP_BIND=127.0.0.1` setzen und neu starten
(`docker compose up -d`).

Belege dürfen bis 10 MB groß sein; der Proxy muss Uploads dieser Größe
zulassen (`client_max_body_size` mindestens `11m`).

nginx:

```nginx
server {
    listen 443 ssl;
    server_name verwaltung.example.org;
    # ssl_certificate / ssl_certificate_key hier eintragen

    client_max_body_size 11m;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

Caddy (Caddyfile; Zertifikate holt Caddy selbst, Uploads sind nicht begrenzt):

```caddy
verwaltung.example.org {
    reverse_proxy 127.0.0.1:8000
}
```

## Fehlersuche

- Logs ansehen: `docker compose logs --tail=100`
- Healthcheck: `docker compose ps` (Zustand `healthy`/`unhealthy`);
  Details: `docker inspect --format '{{json .State.Health}}' <Containername>`
- Fehlermeldung „Schlüsseldatei … ist leer“ oder „nicht lesbar“: `data/secret_key`
  löschen (neuer Schlüssel, Anmeldungen enden) bzw. Besitzrechte prüfen.
- Port belegt („address already in use“): in `.env` einen anderen `APP_PORT`
  setzen und `docker compose up -d` ausführen. Belegung prüfen: `ss -ltnp | grep 8000`
- „Schlüsseldatei … kann nicht angelegt werden“ und der Container startet
  ständig neu: Der gemountete Datenordner gehört `root` (z. B. von Docker auf
  einem fernen Host angelegt), der App-Benutzer darf dort nicht schreiben.
  Ab dieser Version legt das Startskript (`app/docker-entrypoint.sh`) die
  Ordner an, übergibt sie an `app` und gibt root-Rechte vor dem Start ab.
  Ausweichweg für ältere Images: UID/GID ermitteln mit
  `docker run --rm --entrypoint id hausklar:lokal`, dann auf dem
  Host `sudo chown -R <UID>:<GID> <DATENORDNER>`.
- Fehler wie „unable to open database file“ oder „Permission denied“:
  Besitzrechte prüfen, `sudo chown -R 10001:10001 data`
- Upload schlägt mit 413 fehl: `client_max_body_size` im Reverse-Proxy erhöhen.
