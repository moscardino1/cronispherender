"""Strictly licensed archival media search for local Then/Now previews."""
import re
from urllib.parse import urlparse
import requests

from tools.reel_visuals import plain
from tools.openrouter_client import ReviewUnavailable

HEADERS = {'User-Agent': 'CronisphereNews/1.0 (editorial media sourcing)'}


def reusable_archival_license(url):
    parsed = urlparse(str(url).strip())
    if parsed.scheme not in {'http', 'https'} or parsed.hostname not in {'creativecommons.org', 'www.creativecommons.org'}:
        return False
    path = parsed.path.lower().rstrip('/')
    return bool(re.fullmatch(r'/(?:publicdomain/(?:zero/1\.0|mark/1\.0)|licenses/(?:by|by-sa)/(?:1\.0|2\.0|2\.5|3\.0|4\.0))', path))


def request_json(url, **params):
    response = requests.get(url, params=params, headers=HEADERS, timeout=(5, 20))
    if response.status_code == 429:
        raise ReviewUnavailable('Archival media provider rate limited')
    response.raise_for_status()
    return response.json()


def search_commons_archival(query, limit=8):
    data = request_json('https://commons.wikimedia.org/w/api.php', action='query', format='json',
        generator='search', gsrnamespace=6, gsrsearch=query, gsrlimit=min(limit, 20), prop='imageinfo',
        iiprop='url|extmetadata|size|mime|timestamp')
    found = []
    for page in data.get('query', {}).get('pages', {}).values():
        info = (page.get('imageinfo') or [{}])[0]
        meta = info.get('extmetadata') or {}
        def get(key): return plain((meta.get(key) or {}).get('value', ''))
        licence = get('LicenseUrl').replace('http://', 'https://')
        if licence.startswith('//'): licence = 'https:' + licence
        mime = info.get('mime', '')
        if not (mime.startswith('image/') or mime.startswith('video/')): continue
        if not reusable_archival_license(licence) or not get('Artist') or not info.get('descriptionurl') or not info.get('url'): continue
        found.append({'provider': 'Wikimedia Commons', 'remote_id': str(page.get('pageid', '')),
            'source_url': info['descriptionurl'], 'media_url': info['url'], 'media_type': mime,
            'title': plain(page.get('title', '')).removeprefix('File:'), 'author': get('Artist'),
            'license': get('LicenseShortName') or licence, 'license_url': licence,
            'date': get('DateTimeOriginal') or get('Date')})
    return found


def search_archive_org(query, limit=8):
    data = request_json('https://archive.org/advancedsearch.php', q=f'({query}) AND (mediatype:movies OR mediatype:image)',
                        rows=min(limit, 20), output='json',
                        **{'fl[]': ['identifier', 'title', 'creator', 'date', 'mediatype', 'licenseurl']})
    found = []
    for doc in data.get('response', {}).get('docs', []):
        ident = doc.get('identifier')
        if not ident or not re.fullmatch(r'[A-Za-z0-9_.-]+', ident): continue
        meta = request_json(f'https://archive.org/metadata/{ident}')
        record = meta.get('metadata', {})
        licence = record.get('licenseurl') or doc.get('licenseurl', '')
        creator = record.get('creator') or doc.get('creator')
        if isinstance(licence, list): licence = licence[0] if len(licence) == 1 else ''
        if isinstance(creator, list): creator = ', '.join(creator)
        if not creator or not reusable_archival_license(licence): continue
        media = next((f for f in meta.get('files', []) if re.search(r'\.(?:mp4|jpg|jpeg|png)$', f.get('name', ''), re.I)), None)
        if not media: continue
        from urllib.parse import quote
        name = media['name']
        found.append({'provider': 'Internet Archive', 'remote_id': ident,
            'source_url': f'https://archive.org/details/{ident}', 'media_url': f'https://archive.org/download/{ident}/{quote(name)}',
            'media_type': 'video/mp4' if name.lower().endswith('.mp4') else 'image/jpeg',
            'title': str(record.get('title') or doc.get('title') or ident), 'author': str(creator),
            'license': licence, 'license_url': licence, 'date': str(record.get('date') or doc.get('date') or '')})
    return found
