#!/usr/bin/env python3
"""Test a new image and rollback image against an isolated database copy."""
import argparse,base64,hashlib,json,os,shutil,sqlite3,subprocess,tempfile
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--backup',required=True,type=Path);p.add_argument('--image',required=True);p.add_argument('--rollback-image',required=True);a=p.parse_args()
assert os.geteuid()==0,'Für UID 10001 und Docker mit sudo ausführen.'
assert (a.backup/'COMPLETE').is_file() and (a.backup/'app.db').is_file(),'Vollständige Sicherung erforderlich.'
assert not a.backup.is_symlink() and not (a.backup/'app.db').is_symlink(),'Sicherung darf kein Symlink sein.'
assert json.loads((a.backup/'COMPLETE').read_text())['database_sha256']==hashlib.sha256((a.backup/'app.db').read_bytes()).hexdigest(),'Sicherung verändert.'
def values(path):
    with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as db:
        assert db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        result={}
        for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
            quoted='"'+name.replace('"','""')+'"'
            columns=[row[1] for row in db.execute('PRAGMA table_info('+quoted+')')]
            rows=[list(row) for row in db.execute('SELECT * FROM '+quoted)]
            result[name]={'columns':columns,'rows':rows}
        return result
before=values((a.backup/'app.db').resolve())
code="import sys; sys.path.insert(0,'/app'); import importlib; app=importlib.import_module('app').create_app({'TESTING':True,'DATABASE':'/data/app.db','SECRET_KEY':'isolated-update-probe'}); c=app.test_client(); r=c.get('/');\nfor _ in range(5):\n if r.status_code not in (301,302,303,307,308): break\n path=r.headers.get('Location',''); assert path.startswith('/') and not path.startswith('//'); r=c.get(path)\nassert r.status_code==200"
with tempfile.TemporaryDirectory(prefix='app-migration-') as name:
    folder=Path(name);shutil.copyfile(a.backup/'app.db',folder/'app.db');os.chown(folder,10001,10001);os.chmod(folder,0o700);os.chown(folder/'app.db',10001,10001);os.chmod(folder/'app.db',0o600)
    for image in (a.image,a.rollback_image):
        subprocess.run(['docker','run','--rm','--pull','never','--network','none','--read-only','--user','10001:10001',
            '--cap-drop','ALL','--security-opt','no-new-privileges:true','--memory','512m','--pids-limit','128',
            '--tmpfs','/tmp:rw,noexec,nosuid,nodev,size=64m',
            '--mount','type=bind,src='+str(folder)+',dst=/data',
            '-e','APP_DATABASE'+'=/data/app.db','-e','APP_SECRET_KEY'+'=isolated-update-probe',image,'python','-I','-c',code],check=True,timeout=90)
        after=values(folder/'app.db')
        for table,old in before.items():
            assert table in after and set(old['columns'])<=set(after[table]['columns']),'Bestehende Tabelle/Spalte fehlt.'
            indices=[after[table]['columns'].index(v) for v in old['columns']]
            convert=lambda row:[{'blob':v.hex()} if isinstance(v,bytes) else v for v in row]
            canonical=lambda rows:sorted(json.dumps(convert(row),ensure_ascii=False,sort_keys=True) for row in rows)
            assert canonical(old['rows'])==canonical([[row[i] for i in indices] for row in after[table]['rows']]),'Bestandsdaten verändert.'
print('Migration und Rückkehr-Image geprüft; Produktionsdaten nicht verändert.')
