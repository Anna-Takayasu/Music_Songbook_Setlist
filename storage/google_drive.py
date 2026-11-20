"""Google Drive single-file backend using the *signed-in user's* OAuth token.
Requires Drive API enabled and scope https://www.googleapis.com/auth/drive .
Google may require restricted-scope verification for a public application.
"""
import io
import re
import requests
from .common import normalize, WorkspaceError, WorkspaceConflict

_API = 'https://www.googleapis.com/drive/v3/files'
_UPLOAD = 'https://www.googleapis.com/upload/drive/v3/files'
_FILE_RE = re.compile(r'(?:/file/d/|[?&]id=)([a-zA-Z0-9_-]{15,})')


def file_id(value):
    value = (value or '').strip()
    m = _FILE_RE.search(value)
    if m:
        return m.group(1)
    if re.fullmatch(r'[a-zA-Z0-9_-]{15,}', value):
        return value
    raise WorkspaceError('Paste a Google Drive file link (not a folder link).')


def _request(method, url, token, **kwargs):
    if not token:
        raise WorkspaceError('Sign in with Google and grant Drive permissions.')
    headers = kwargs.pop('headers', {})
    headers['Authorization'] = 'Bearer ' + token
    try:
        response = requests.request(method, url, headers=headers, timeout=30, **kwargs)
    except requests.RequestException as e:
        raise WorkspaceError(f'Google Drive network error: {e}') from e
    if not response.ok:
        detail = response.status_code
        if response.status_code == 401:
            raise WorkspaceError('Google access expired. Sign out and sign in again.')
        if response.status_code == 403:
            raise WorkspaceError('Google denied access. Check file sharing and Drive API consent.')
        if response.status_code == 404:
            raise WorkspaceError('File not found or not shared with this Google account.')
        raise WorkspaceError(f'Google Drive error HTTP {detail}: {response.text[:250]}')
    return response


def load(link, token):
    fid = file_id(link)
    meta = _request('GET', _API + '/' + fid, token,
                    params={'fields': 'id,name,mimeType,version,modifiedTime', 'supportsAllDrives': 'true'}).json()
    if meta.get('mimeType') != 'application/json' and not meta.get('name', '').lower().endswith('.json'):
        raise WorkspaceError('Choose a .json file (not a Google Doc or folder).')
    data = _request('GET', _API + '/' + fid, token,
                    params={'alt': 'media', 'supportsAllDrives': 'true'}).json()
    return normalize(data), str(meta['version']), meta['name']


def save(link, token, data, expected_version):
    fid = file_id(link)
    # This version check detects common conflicts; Drive does not make this
    # read-check-update sequence a transaction. Encourage manual backups.
    meta = _request('GET', _API + '/' + fid, token,
                    params={'fields': 'version', 'supportsAllDrives': 'true'}).json()
    if str(meta['version']) != str(expected_version):
        raise WorkspaceConflict('Google Drive file changed since you loaded it. Download a backup, then reload and reconcile before saving.')
    import json
    payload = json.dumps(normalize(data), ensure_ascii=False, indent=2).encode('utf-8')
    _request('PATCH', _UPLOAD + '/' + fid, token,
             params={'uploadType': 'media', 'supportsAllDrives': 'true'},
             data=payload, headers={'Content-Type': 'application/json; charset=utf-8'})
    new_meta = _request('GET', _API + '/' + fid, token,
                        params={'fields': 'version', 'supportsAllDrives': 'true'}).json()
    return str(new_meta['version'])
