"""Supabase workspace backend, with RLS and optimistic locking via an RPC."""
from .common import normalize, WorkspaceConflict, WorkspaceError

def client(url, key):
    from supabase import create_client
    return create_client(url, key)

def sign_in(db, email, password):
    result = db.auth.sign_in_with_password({'email': email, 'password': password})
    if not result.session:
        raise WorkspaceError('Login failed. Check credentials or confirm email.')
    return result

def sign_up(db, email, password):
    return db.auth.sign_up({'email': email, 'password': password})

def list_bands(db):
    return db.table('bands').select('id,name,version').order('name').execute().data or []

def create_band(db, name):
    result = db.rpc('create_band_workspace', {'p_name': name}).execute()
    return result.data

def load(db, band_id):
    rows = db.table('bands').select('workspace,version,name').eq('id', band_id).limit(1).execute().data
    if not rows:
        raise WorkspaceError('Band not found or no membership permission.')
    row = rows[0]
    data = normalize(row['workspace'])
    data['workspace_name'] = row['name']
    return data, int(row['version'])

def save(db, band_id, data, expected_version):
    result = db.rpc('save_band_workspace', {
        'p_id': band_id, 'p_expected': int(expected_version), 'p_workspace': normalize(data)
    }).execute()
    if result.data is None:
        raise WorkspaceConflict('This band was updated by someone else. Export your draft and reload.')
    return int(result.data)
