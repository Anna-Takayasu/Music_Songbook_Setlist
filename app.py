"""Bluegrass Songbook & Setlist: local JSON / Google Drive / Supabase.

Designed to preserve existing songbook.py, transpose.py and setlist_ui.py.
Cloud changes are committed with the 'Save shared workspace' button.
"""
import io
import json
import re
import uuid
from copy import deepcopy

import streamlit as st
from songbook import export_docx, import_docx, synth_preview, preview_html
from transpose import KEYS, parse_key, transpose_song
from storage.common import empty_workspace, normalize, encode, WorkspaceConflict, WorkspaceError
from storage import google_drive, supabase_store

st.set_page_config(page_title='Songbook & Setlist', page_icon='🎻', layout='wide')
FIELDS = ('songs', 'sets', 'occasion_presets', 'setlist_history')
MODES = ('Local JSON', 'Google Drive JSON', 'Supabase')


def initialize():
    for k,v in empty_workspace().items():
        if k not in st.session_state:
            st.session_state[k] = deepcopy(v)
    defaults = {'edit': -1, 'storage_mode': 'Local JSON', 'drive_link': '',
                'saved_version': None, 'loaded_identity': None, 'band_id': None,
                'db': None, 'dirty': False, 'has_loaded': False}
    for k,v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


def workspace():
    return normalize({k: deepcopy(st.session_state[k]) for k in FIELDS} |
                     {'workspace_name': st.session_state.get('workspace_name', 'My Band')})


def install(data, *, version=None, identity=None):
    data = normalize(data)
    for k in FIELDS:
        st.session_state[k] = deepcopy(data[k])
    # Reject stale numeric references when importing an independently
    # generated workspace. Historical snapshots have their own song IDs.
    count = len(st.session_state.songs)
    for plan in st.session_state.sets:
        if isinstance(plan, dict):
            plan['songs'] = [idx for idx in plan.get('songs', [])
                             if isinstance(idx, int) and 0 <= idx < count]
    st.session_state.workspace_name = data.get('workspace_name', 'My Band')
    st.session_state.edit = -1
    st.session_state.saved_version = version
    st.session_state.loaded_identity = identity
    st.session_state.has_loaded = True
    st.session_state.dirty = False


def changed():
    st.session_state.dirty = True


def clear_workspace():
    install(empty_workspace())


def merge(data):
    incoming = normalize(data)
    known_ids = {s.get('id') for s in st.session_state.songs}
    known_titles = {s.get('title','').strip().casefold() for s in st.session_state.songs}
    n = 0
    for song in incoming['songs']:
        if song.get('id') not in known_ids and song['title'].strip().casefold() not in known_titles:
            st.session_state.songs.append(song)
            known_ids.add(song.get('id'))
            known_titles.add(song['title'].strip().casefold())
            n += 1
    seen = {json.dumps(s,sort_keys=True,ensure_ascii=False) for s in st.session_state.setlist_history}
    for history in incoming['setlist_history']:
        signature = json.dumps(history,sort_keys=True,ensure_ascii=False)
        if signature not in seen:
            st.session_state.setlist_history.append(history)
            seen.add(signature)
    for k,v in incoming['occasion_presets'].items():
        st.session_state.occasion_presets.setdefault(k,v)
    changed()
    return n


def google_token():
    try:
        if st.user.is_logged_in:
            return st.user.tokens.get('access')
    except (KeyError, AttributeError):
        pass
    return None


def settings():
    st.title('Storage settings')
    st.caption('Each band may choose a local JSON file, one private Google Drive JSON file, or a Supabase workspace.')
    selection = st.radio('Storage provider', MODES, index=MODES.index(st.session_state.storage_mode))
    if selection != st.session_state.storage_mode:
        st.session_state.storage_mode = selection
        st.session_state.saved_version = None
        st.session_state.loaded_identity = None
        st.session_state.has_loaded = False
        st.session_state.edit = -1
        # Never display data from a different band after switching storage.
        clear_workspace()
        st.rerun()
    mode = st.session_state.storage_mode
    if mode == 'Local JSON':
        st.success('Local JSON mode works without login. Import or export your files below.')
        st.warning('On Streamlit Cloud, local data exists only for this browser session. Download a JSON backup before leaving.')
        st.session_state.has_loaded = True
    elif mode == 'Google Drive JSON':
        st.info('Use a **file** link to an existing JSON file shared with your Google account (not a folder link).')
        try:
            logged_in = st.user.is_logged_in
        except Exception:
            logged_in = False
        if not logged_in:
            if st.button('Sign in with Google'):
                try:
                    st.login()
                except Exception as e:
                    st.error('Configure Google OAuth in Streamlit secrets before login. ' + str(e))
            st.stop()
        st.write('Signed in as:', st.user.get('email','Google user'))
        if st.button('Sign out from Google'):
            clear_workspace()
            st.logout()
        link = st.text_input('Google Drive JSON file link', key='drive_link')
        if st.button('Load shared JSON', disabled=not bool(link.strip())):
            try:
                identity = 'google:' + google_drive.file_id(link)
                data,version,name = google_drive.load(link,google_token())
                install(data,version=version,identity=identity)
                st.success(f'Loaded {name}.')
                st.rerun()
            except Exception as e:
                st.error(str(e))
        if st.session_state.loaded_identity and st.session_state.loaded_identity.startswith('google:'):
            st.write('Loaded Google Drive file:', st.session_state.loaded_identity.split(':',1)[1])
    else:
        st.info('Each member signs in with their own Supabase account. Workspace access is restricted by database membership.')
        config=st.secrets.get('supabase',{})
        if not config.get('url') or not config.get('publishable_key'):
            st.error('Set supabase.url and supabase.publishable_key in Streamlit secrets first.')
            st.stop()
        if st.session_state.db is None:
            st.session_state.db = supabase_store.client(config['url'],config['publishable_key'])
        db=st.session_state.db
        if not st.session_state.get('supa_user'):
            with st.form('supa_login'):
                email=st.text_input('Email')
                password=st.text_input('Password',type='password')
                submit=st.form_submit_button('Log in')
                register=st.form_submit_button('Register')
            if submit or register:
                try:
                    result = (supabase_store.sign_up(db,email,password) if register
                              else supabase_store.sign_in(db,email,password))
                    if register:
                        st.info('If email confirmation is enabled, confirm your email and log in.')
                    else:
                        st.session_state.supa_user = str(result.user.id)
                        st.rerun()
                except Exception as e:
                    st.error(str(e))
            st.stop()
        st.write('User ID:', st.session_state.supa_user)
        if st.button('Log out of Supabase'):
            db.auth.sign_out()
            st.session_state.db = None
            st.session_state.pop('supa_user',None)
            clear_workspace()
            st.rerun()
        with st.form('create_band'):
            band_name=st.text_input('New band name')
            create=st.form_submit_button('Create band')
            if create:
                try:
                    supabase_store.create_band(db,band_name)
                    st.success('Band created. Choose it below.')
                    st.rerun()
                except Exception as e: st.error(str(e))
        try:
            bands=supabase_store.list_bands(db)
        except Exception as e:
            st.error('Could not list bands. Did you run supabase_setup.sql? '+str(e))
            st.stop()
        options={b['name']+' — '+b['id'][:8]: b['id'] for b in bands}
        if options:
            choice=st.selectbox('Your band',list(options))
            if st.button('Load selected band'):
                try:
                    band_id=options[choice]
                    data,version=supabase_store.load(db,band_id)
                    install(data,version=version,identity='supa:'+band_id)
                    st.session_state.band_id=band_id
                    st.rerun()
                except Exception as e: st.error(str(e))
        else:
            st.warning('No bands assigned yet. Create one, or ask the owner to add your account.')
        with st.expander('Band owner: add existing member by Supabase user ID'):
            member_id=st.text_input('Member UUID')
            if st.button('Add member') and options and member_id:
                try:
                    db.rpc('add_band_member',{'p_band': options[choice], 'p_user': member_id}).execute()
                    st.success('Member added.')
                except Exception as e: st.error(str(e))
    st.divider()
    st.subheader('Portable JSON backup')
    st.download_button('Download complete workspace', encode(workspace()),
                       file_name='band_workspace.json',mime='application/json')


def save_shared():
    mode=st.session_state.storage_mode
    if mode == 'Local JSON':
        st.info('Local mode: use Download complete JSON backup. No server-side save.')
        return
    identity=st.session_state.loaded_identity
    version=st.session_state.saved_version
    if not identity or version is None:
        st.error('Load your cloud workspace from Settings before saving.')
        return
    try:
        if mode == 'Google Drive JSON':
            if identity != 'google:'+google_drive.file_id(st.session_state.drive_link):
                raise WorkspaceError('The file link has changed. Reload the chosen file first.')
            new_version=google_drive.save(st.session_state.drive_link,google_token(),workspace(),version)
        else:
            if identity != 'supa:'+str(st.session_state.band_id):
                raise WorkspaceError('Selected band changed. Reload the workspace first.')
            new_version=supabase_store.save(st.session_state.db,st.session_state.band_id,workspace(),version)
        st.session_state.saved_version=new_version
        st.session_state.dirty=False
        st.success('Saved to shared storage.')
    except WorkspaceConflict as e:
        st.error(str(e))
    except Exception as e:
        st.error('Save failed: '+str(e))


def library_sidebar():
    st.header('Library')
    st.caption(f'{len(st.session_state.songs)} songs · {st.session_state.storage_mode}')
    if st.session_state.storage_mode != 'Local JSON':
        st.button('💾 Save shared workspace',on_click=save_shared,use_container_width=True,
                  disabled=not bool(st.session_state.loaded_identity))
        st.caption('Save changes after editing songs, setlists or historical concerts. Use Settings to reload.')
    if st.session_state.dirty:
        st.warning('Unsaved changes. Export a backup before reloading.')
    incoming=st.file_uploader('Import Word sheet (.docx)',type=['docx'])
    if incoming and st.button('Import DOCX'):
        try:
            imported=import_docx(io.BytesIO(incoming.getvalue()))
            added=merge({'songs': imported})
            st.success(f'Added {added} songs.')
            st.rerun()
        except Exception as e: st.error(str(e))
    source=st.file_uploader('Import complete workspace or songs (.json)',type=['json'])
    behavior=st.radio('Import action',['Replace everything','Merge songs and history'],index=0)
    if source and st.button('Import JSON'):
        try:
            data=json.loads(source.getvalue().decode('utf-8'))
            if behavior=='Replace everything':
                current_id=st.session_state.loaded_identity
                current_version=st.session_state.saved_version
                install(data,version=current_version,identity=current_id)
                changed()
                st.success('All previous songs, including demos, were replaced.')
            else:
                n=merge(data)
                st.success(f'Merged {n} new songs.')
            st.rerun()
        except Exception as e: st.error(str(e))
    st.download_button('Download complete JSON backup',encode(workspace()),
                       file_name='band_workspace.json',mime='application/json')
    if st.session_state.songs:
        try:
            output=io.BytesIO()
            export_docx(st.session_state.songs).save(output)
            st.download_button('📄 Export Word songbook',output.getvalue(),
                               file_name='Bluegrass_Songbook.docx',
                               mime='application/vnd.openxmlformats-officedocument.wordprocessingml.document')
        except Exception as e: st.error('Word export: '+str(e))
    st.caption('Chord boxes: one token = 2 beats, - holds chord, [2/4] short measure.')


def song_editor(i):
    if not (0<=i<len(st.session_state.songs)):
        st.info('Choose a song on the left, or add a new one.')
        return
    s=st.session_state.songs[i]
    st.subheader('Edit arrangement')
    with st.expander('🎼 Transpose all chords',expanded=True):
        detected=parse_key(s.get('key',''))
        default=''.join(detected) if detected else ''
        c1,c2=st.columns(2)
        source=c1.text_input('Current sounding key',value=default,key=f'sourcekey{i}')
        target=c2.selectbox('New key',KEYS,index=KEYS.index(default) if default in KEYS else 0,key=f'targetkey{i}')
        if st.button('Transpose this song',key=f'transpose{i}'):
            try:
                updated=transpose_song(s,target,source_key=source)
                updated['id']=s.get('id',str(uuid.uuid4()))
                st.session_state.songs[i]=updated
                for j in range(len(s.get('sections',[]))):
                    st.session_state.pop(f'c{i}_{j}',None)
                changed()
                st.rerun()
            except ValueError as e: st.error(str(e))
    with st.form(f'editform{i}'):
        title=st.text_input('Title',value=s.get('title',''))
        artist=st.text_input('Artist / version',value=s.get('artist',''))
        a,b,c,d=st.columns(4)
        key=a.text_input('Key / shapes',value=s.get('key',''))
        kind=b.selectbox('Category',['Song','Instrumental'],index=1 if s.get('kind')=='Instrumental' else 0)
        capo=c.text_input('Capo',value=str(s.get('capo','None')))
        bpm=d.text_input('BPM',value=str(s.get('bpm','')))
        structure=st.text_area('Playing order / structure',value=s.get('structure',''),height=72)
        notes=st.text_area('Notes',value=s.get('notes',''),height=65)
        st.markdown('**Sections — each chord token is a two-beat box**')
        sections=[]
        for j,p in enumerate(s.get('sections',[])):
            a,b=st.columns([1,3])
            name=a.text_input('Section name',value=p.get('name',''),key=f'n{i}_{j}')
            chords=b.text_area('Chord boxes',value=p.get('chords',''),key=f'c{i}_{j}',height=95)
            sections.append({'name':name,'chords':chords})
        lyrics=st.text_area('Lyrics',value=s.get('lyrics',''),height=160,
                            help='**bold** and [color=blue]colored[/color] text are supported.')
        layouts=['Auto','Two columns','One column']
        current=s.get('lyrics_layout','Auto')
        layout=st.selectbox('Word lyrics layout',layouts,index=layouts.index(current) if current in layouts else 0)
        if st.form_submit_button('Save changes',type='primary'):
            s.update({'title':title,'artist':artist,'key':key,'kind':kind,'capo':capo,
                      'bpm':bpm,'structure':structure,'notes':notes,'sections':sections,
                      'lyrics':lyrics,'lyrics_layout':layout})
            changed()
            st.rerun()
    with st.expander('👁 Preview chord sheet and formatted lyrics',expanded=True):
        try: st.html(preview_html(s))
        except Exception as e: st.error(str(e))
    try:
        st.download_button('▶ Chord audio preview (WAV)',synth_preview(s),
          file_name=re.sub(r'[^a-zA-Z0-9_-]','_',s.get('title','song'))+'_preview.wav',mime='audio/wav')
    except Exception as e: st.warning('Audio unavailable: '+str(e))
    c1,c2,c3=st.columns(3)
    if c1.button('Add section'):
        s.setdefault('sections',[]).append({'name':'New section','chords':'G G C D'})
        changed();st.rerun()
    if c2.button('Duplicate song'):
        clone=deepcopy(s);clone['id']=str(uuid.uuid4());clone['title']+=' (copy)'
        st.session_state.songs.append(clone);st.session_state.edit=len(st.session_state.songs)-1
        changed();st.rerun()
    with c3.popover('Delete song'):
        if st.button('Confirm delete',key=f'delete{i}'):
            # Current draft sets use numeric song positions. Remove the
            # deleted song and shift positions above it to avoid wrong titles.
            for plan in st.session_state.sets:
                plan['songs'] = [idx - 1 if idx > i else idx
                                 for idx in plan.get('songs', [])
                                 if isinstance(idx, int) and idx != i]
            st.session_state.songs.pop(i)
            st.session_state.edit=-1
            changed();st.rerun()


def songbook_page():
    st.title('🎻 Bluegrass Songbook Builder')
    st.caption('Two beats per chord box · Transposition · Lyric formatting · Word export')
    ordering=st.selectbox('View order', ['Songs A–Z, then instrumentals A–Z','All titles A–Z','Instrumentals first','Original / entry order'])
    if st.button('＋ Add new song'):
        st.session_state.songs.append({'id':str(uuid.uuid4()),'title':'New song','artist':'','key':'G',
         'kind':'Song','capo':'None','bpm':'','notes':'','structure':'','lyrics':'','duration_seconds':0,
         'origin':'Cover','vocalist':'','mood':'Medium','sections':[{'name':'Verse','chords':'G G C D'}]})
        st.session_state.edit=len(st.session_state.songs)-1
        changed();st.rerun()
    songs=st.session_state.songs
    indices=list(range(len(songs)))
    if ordering=='Songs A–Z, then instrumentals A–Z':
        indices.sort(key=lambda i:(songs[i].get('kind')=='Instrumental',songs[i].get('title','').casefold()))
    elif ordering=='All titles A–Z':
        indices.sort(key=lambda i:songs[i].get('title','').casefold())
    elif ordering=='Instrumentals first':
        indices.sort(key=lambda i:(songs[i].get('kind')!='Instrumental',songs[i].get('title','').casefold()))
    left,right=st.columns([1,2])
    with left:
        if not songs: st.info('Empty library. Add a song or import JSON / Word in the sidebar.')
        for i in indices:
            s=songs[i]
            icon='🎻' if s.get('kind')=='Instrumental' else '🎤'
            if st.button(f"{icon} {s.get('title','')} ({s.get('key','')})",key=f'open{i}',use_container_width=True):
                st.session_state.edit=i;st.rerun()
    with right: song_editor(st.session_state.edit)


initialize()
with st.sidebar:
    st.title('🎻 Songbook & Setlist')
    page=st.radio('Start here',['Songbook','Setlist','Settings'])
    st.divider()
    st.caption('Storage: '+st.session_state.storage_mode)
    if page != 'Settings':
        library_sidebar()

if page=='Settings':
    settings()
else:
    if st.session_state.storage_mode != 'Local JSON' and not st.session_state.loaded_identity:
        st.warning('This cloud workspace is not loaded. Open Settings and connect before editing.')
        st.stop()
    if page=='Songbook':
        songbook_page()
    else:
        from setlist_ui import render
        render()
        # Setlist may update session_state directly; save with sidebar button on next rerun.
