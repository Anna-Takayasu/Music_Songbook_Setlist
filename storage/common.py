import copy
import json
import uuid

class WorkspaceConflict(Exception):
    pass

class WorkspaceError(Exception):
    pass


def empty_workspace():
    return {'format_version': 3, 'workspace_name': 'My Band', 'songs': [], 'sets': [],
            'occasion_presets': {}, 'setlist_history': []}


def normalize(data):
    if isinstance(data, list):
        data = {'songs': data}
    if not isinstance(data, dict) or not isinstance(data.get('songs', []), list):
        raise WorkspaceError('JSON must contain a songs list, or be a songs list.')
    result = empty_workspace()
    for key in result:
        if key in data:
            result[key] = copy.deepcopy(data[key])
    result['setlist_history'] = copy.deepcopy(data.get('setlist_history', data.get('history', [])))
    if not isinstance(result['sets'], list) or not isinstance(result['setlist_history'], list) or not isinstance(result['occasion_presets'], dict):
        raise WorkspaceError('Invalid setlist, history or occasion data.')
    seen = set()
    for song in result['songs']:
        if not isinstance(song, dict):
            raise WorkspaceError('Every song must be an object.')
        song.setdefault('title', 'Untitled')
        if not song.get('id') or song['id'] in seen:
            song['id'] = str(uuid.uuid4())
        seen.add(song['id'])
    return result


def encode(data):
    return json.dumps(normalize(data), ensure_ascii=False, indent=2)
