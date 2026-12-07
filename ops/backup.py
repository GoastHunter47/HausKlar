#!/usr/bin/env python3
"""Consistent SQLite backup and private environment copy. Run before updates."""
import hashlib,json,os,shutil,sqlite3,tempfile
from datetime import datetime,timezone
from pathlib import Path
os.umask(0o077)
root=Path(__file__).resolve().parents[1]
source=root/'data'/'app.db';env=root/'.env'
assert source.is_file() and not source.is_symlink(),'Datenbank fehlt oder ist ein Symlink.'
assert env.is_file() and not env.is_symlink() and not env.stat().st_mode&0o077,'Private .env mit Modus 600 erforderlich.'
folder=root/'backups';folder.mkdir(mode=0o700,exist_ok=True)
assert not folder.is_symlink() and not folder.stat().st_mode&0o077,'Sicherungsordner ist nicht privat.'
target=Path(tempfile.mkdtemp(prefix=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ-'),dir=folder))
with sqlite3.connect(source.as_uri()+'?mode=ro',uri=True) as db,sqlite3.connect(target/'app.db') as copy:
    db.backup(copy)
    assert copy.execute('PRAGMA integrity_check').fetchone()[0]=='ok','Integritätsprüfung fehlgeschlagen.'
shutil.copyfile(env,target/'.env');(target/'.env').chmod(0o600);(target/'app.db').chmod(0o600)
(target/'COMPLETE').write_text(json.dumps({'database_sha256':hashlib.sha256((target/'app.db').read_bytes()).hexdigest()}))
print(target)
