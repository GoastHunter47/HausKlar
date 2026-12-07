#!/bin/sh
# Richtet als root die Schreibrechte im Datenordner ein und gibt dann root ab.
# Als Nicht-root wird das Kommando unverändert gestartet.
set -eu

if [ "$(id -u)" = "0" ]; then
    db_datei="${APP_DATABASE:-/data/app.db}"
    belege="${APP_BELEG_DATEIEN:-/data/belege}"
    verzeichnisse="$(dirname "$db_datei")
$belege"
    if [ -n "${APP_SECRET_KEY_DATEI:-}" ]; then
        verzeichnisse="$verzeichnisse
$(dirname "$APP_SECRET_KEY_DATEI")"
    fi
    old_ifs="$IFS"
    IFS='
'
    for verzeichnis in $verzeichnisse; do
        mkdir -p "$verzeichnis"
        # Nur fremde Einträge übergeben; bereits passende bleiben unberührt.
        find "$verzeichnis" ! -user app -exec chown app:app {} +
    done
    IFS="$old_ifs"
    export HOME=/home/app
    exec setpriv --reuid=app --regid=app --init-groups -- "$@"
fi

exec "$@"
