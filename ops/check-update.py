#!/usr/bin/env python3
"""Read-only stable-release check. Does not install updates or need a GitHub token."""
import json,re,sys
from pathlib import Path
from urllib.request import build_opener,ProxyHandler,HTTPRedirectHandler,Request
from urllib.error import HTTPError
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None
def version(text):
    match=re.fullmatch(r'v?(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})',text)
    if not match:raise ValueError('Keine stabile Versionsnummer.')
    return tuple(map(int,match.groups()))
def check(root=None,opener=None):
    root=Path(root) if root is not None else Path(__file__).resolve().parents[1]
    info=json.loads((root/'release.json').read_text());installed=info['version'];version(installed)
    repo=info['repository'];host=info['hostname']
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*',repo):raise ValueError('Ungültiges Repository.')
    if not re.fullmatch(r'[a-z0-9][a-z0-9.-]*',host):raise ValueError('Ungültiger Host.')
    url=('https://api.github.com' if host=='github.com' else 'https://'+host+'/api/v3')+'/repos/'+repo+'/releases/latest'
    opener=opener or build_opener(ProxyHandler({}),NoRedirect())
    request=Request(url,headers={'Accept':'application/vnd.github+json','User-Agent':'application-version-check'})
    try:
        with opener.open(request,timeout=8) as response:
            data=response.read(65537)
            if len(data)>65536:raise ValueError('Antwort zu groß.')
    except HTTPError as error:
        if error.code==404:return {'state':'no_public_release','installed_version':installed,'update_available':None}
        raise
    release=json.loads(data)
    if release.get('draft') is not False or release.get('prerelease') is not False:raise ValueError('Kein stabiles Release.')
    latest=release['tag_name'];newer=version(latest)>version(installed)
    return {'state':'update_available' if newer else 'up_to_date','installed_version':installed,
        'latest_version':latest.removeprefix('v'),'update_available':newer,
        'release_url':'https://'+host+'/'+repo+'/releases/tag/'+latest}
if __name__=='__main__':
    try:print(json.dumps(check(),ensure_ascii=False))
    except Exception as error:
        print(json.dumps({'state':'unavailable','update_available':None,'error_type':type(error).__name__}));sys.exit(2)
