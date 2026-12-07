import io, json, csv
from datetime import date
from uuid import uuid4
import streamlit as st
from setlist_engine import generate_set,calculate,clock,seconds
from setlist_constraints import generate_constrained_set, preserve_previous_order
from songbook import export_docx

from setlist_word import export_setlist_word, SETLIST_WORD_VERSION


MOODS=['Calm','Gentle','Medium','Energetic','High energy']


def changed():
    st.session_state.dirty = True
    st.session_state.workspace_dirty = True


def history_snapshots(songs, sets):
    # Historical setlists are immutable snapshots using stable song identity.
    result=[]
    for plan in sets:
        entries=[]
        for idx in plan.get('songs', []):
            if isinstance(idx, int) and 0 <= idx < len(songs):
                s=songs[idx]
                entries.append({'song_id': s.get('id', ''),
                                'title': s.get('title', ''),
                                'duration_seconds': seconds(s),
                                'origin': s.get('origin', 'Unspecified'),
                                'vocalist': s.get('vocalist', '')})
        result.append({'name': plan.get('name', 'Set'), 'songs': entries,
                       'duration': plan.get('duration', 40),
                       'buffer': plan.get('buffer', 20),
                       'covers': plan.get('covers', 2),
                       'start': plan.get('start', 'Energetic'),
                       'end': plan.get('end', 'Energetic')})
    return result


def resolve_historical_song(entry, songs):
    # Prefer ID, then unique normalized title. Never guess ambiguous matches.
    sid=entry.get('song_id')
    matches=[i for i,s in enumerate(songs) if sid and s.get('id')==sid]
    if len(matches)==1:
        return matches[0]
    title=entry.get('title','').strip().casefold()
    matches=[i for i,s in enumerate(songs)
             if title and s.get('title','').strip().casefold()==title]
    return matches[0] if len(matches)==1 else None


def history_panel(songs):
    st.subheader('5 · Setlist history')
    history=st.session_state.setdefault('setlist_history', [])
    with st.expander('Save this concert to history', expanded=False):
        title=st.text_input('Concert title', key='history_title')
        performed=st.date_input('Concert date', value=date.today(), key='history_date')
        venue=st.text_input('Venue (optional)',key='history_venue')
        notes=st.text_area('Notes (optional)', key='history_notes',height=65)
        if st.button('Save concert snapshot', type='primary'):
            if not title.strip():
                st.warning('Enter a concert title.')
            elif not any(p.get('songs') for p in st.session_state.sets):
                st.warning('Add at least one song to a set first.')
            else:
                history.append({'id': str(uuid4()), 'title': title.strip(),
                                'date': performed.isoformat(), 'venue': venue.strip(),
                                'notes': notes, 'sets': history_snapshots(songs,st.session_state.sets)})
                changed()
                st.success('Saved to workspace history. Save the shared workspace or download a JSON backup.')
                st.rerun()
    if not history:
        st.info('No historical concerts yet. Save your first setlist above.')
        return
    options=sorted(range(len(history)),key=lambda i:history[i].get('date',''),reverse=True)
    chosen=st.selectbox('Previous concerts', options,
                        format_func=lambda i:f"{history[i].get('date','')} · {history[i].get('title','Concert')}")
    concert=history[chosen]
    st.caption(f"{concert.get('venue','')} · {len(concert.get('sets',[]))} sets")
    past_titles=[e.get('title','') for p in concert.get('sets',[]) for e in p.get('songs',[])]
    st.write(' → '.join(past_titles) if past_titles else 'No songs stored')
    if st.button('Use this concert as editable setlist'):
        new_sets=[]
        missing=[]
        for part in concert.get('sets',[]):
            indices=[]
            for entry in part.get('songs',[]):
                idx=resolve_historical_song(entry,songs)
                if idx is None:
                    missing.append(entry.get('title','Unknown'))
                else:
                    indices.append(idx)
            new_sets.append({'name': part.get('name','Set'),
                             'songs': indices,
                             'duration': part.get('duration',40),
                             'buffer': part.get('buffer',20),
                             'covers': part.get('covers',2),
                             'start':part.get('start','Energetic'),
                             'end':part.get('end','Energetic')})
        st.session_state.sets=new_sets
        st.session_state.pop('history_compare',None)
        changed()
        if missing:
            st.warning('Some songs were not found in your current repertoire: '+', '.join(missing))
        st.rerun()
    if len(history)>=2:
        other=st.selectbox('Compare with', [i for i in options if i!=chosen],
                           format_func=lambda i:f"{history[i].get('date','')} · {history[i].get('title','Concert')}")
        def ids(concert):
            return {str(e.get('song_id') or e.get('title','').strip().casefold())
                    for p in concert.get('sets',[]) for e in p.get('songs',[])}
        first,second=ids(concert),ids(history[other])
        c1,c2,c3=st.columns(3)
        c1.metric('Songs in both',len(first & second))
        c2.metric('Only selected concert',len(first-second))
        c3.metric('Only comparison concert',len(second-first))


def render():
    st.title('🎤 Setlist planner')
    st.error("VERSION TEST 1207 — UPDATED SETLIST UI")
    st.caption('Create a timed show, control covers and moods, reorder songs, and save past concerts.')
    songs=st.session_state.songs
    for plan in st.session_state.get('sets',[]):
        original=plan.get('songs',[])
        plan['songs']=[i for i in original if isinstance(i,int) and 0<=i<len(songs)]
        if plan['songs'] != original: changed()
    if 'sets' not in st.session_state: st.session_state.sets=[]
    if 'occasion_presets' not in st.session_state: st.session_state.occasion_presets={}
    if 'active_occasion' not in st.session_state: st.session_state.active_occasion='Custom'
    with st.expander('1 · Song metadata — durations, vocalist, origin and mood',expanded=True):
        st.caption('Only songs with a duration greater than zero can be selected automatically. Edit and save metadata before generating.')
        import pandas as pd
        data=[{'ID':i,'Song':s['title'],'Duration (sec)':seconds(s),'Original / Cover':s.get('origin','Unspecified'),
               'Occasions':', '.join(s.get('occasions',[])), 'Styles':', '.join(s.get('styles',[])),
               'Main vocalist':s.get('vocalist','Instrumental' if s.get('kind')=='Instrumental' else ''),
               'Mood':s.get('mood','Medium')} for i,s in enumerate(songs)]
        edit=st.data_editor(pd.DataFrame(data),hide_index=True,use_container_width=True,num_rows='fixed',disabled=['ID','Song'],
              column_config={'Original / Cover':st.column_config.SelectboxColumn(options=['Original','Cover','Unspecified'],required=True),
                             'Mood':st.column_config.SelectboxColumn(options=MOODS,required=True),
                             'Duration (sec)':st.column_config.NumberColumn(min_value=0,max_value=3600,step=10,required=True)},key='metadata_grid')
        if st.button('Save song metadata'):
            for row in edit.to_dict('records'):
                s=songs[int(row['ID'])]
                s['duration_seconds']=int(row['Duration (sec)'] or 0)
                s['origin']=row['Original / Cover']
                s['vocalist']=str(row['Main vocalist'] or '')
                s['mood']=row['Mood']
                s['occasions']=[v.strip() for v in str(row.get('Occasions') or '').split(',') if v.strip()]
                s['styles']=[v.strip() for v in str(row.get('Styles') or '').split(',') if v.strip()]
            changed()
            st.success('Song metadata saved. Save the shared workspace or download JSON.')
            st.rerun()
    st.subheader('2 · Occasion and style restrictions')
    st.caption('Give each repertoire entry tags in Song metadata above. A song can be both a Cover and Christmas, and have multiple styles (for example Bluegrass, Folk).')
    all_styles=sorted({tag for song in songs for tag in song.get('styles',[]) if tag},key=str.casefold)
    all_occasions=sorted({tag for song in songs for tag in song.get('occasions',[]) if tag},key=str.casefold)
    presets=st.session_state.occasion_presets
    names=['Custom']+sorted(presets,key=str.casefold)
    active=st.selectbox('Choose an occasion preset', names, index=names.index(st.session_state.active_occasion) if st.session_state.active_occasion in names else 0)
    if active != st.session_state.active_occasion:
        st.session_state.active_occasion=active
        for k in ['occasion_tags','xmas_rule','style_rule','style_tags','bg_share']:
            st.session_state.pop('rule_'+k,None)
    preset=presets.get(active,{})
    a,b=st.columns(2)
    with a:
        selected_tags=st.multiselect('Occasion tags to include',all_occasions,default=[v for v in preset.get('occasion_tags',[]) if v in all_occasions],key='rule_occasion_tags',help='Leave empty for all occasions. Multiple selected tags mean OR.')
        christmas=st.selectbox('Christmas songs', ['Include','Exclude','Only Christmas'], index=['Include','Exclude','Only Christmas'].index(preset.get('xmas_rule','Include')),key='rule_xmas_rule')
    with b:
        style_rule=st.selectbox('Musical style restriction',['Any style','Include selected styles','Exclude selected styles'],index=['Any style','Include selected styles','Exclude selected styles'].index(preset.get('style_rule','Any style')),key='rule_style_rule')
        style_tags=st.multiselect('Styles',all_styles,default=[v for v in preset.get('style_tags',[]) if v in all_styles],key='rule_style_tags')
    min_bluegrass=st.slider('Minimum Bluegrass share (target % of songs)',0,100,value=int(preset.get('bg_share',0)),step=10,key='rule_bg_share',help='Targets the proportion of selected songs tagged Bluegrass. If insufficient eligible songs fit, the planner reports a shortfall.')
    new_name=st.text_input('Save these restrictions as a named occasion (e.g. Christmas concert, Bluegrass night)',key='new_preset_name')
    if st.button('Save / update occasion preset'):
        if not new_name.strip(): st.warning('Enter a name to save your occasion settings.')
        else:
            presets[new_name.strip()]={'occasion_tags':selected_tags,'xmas_rule':christmas,'style_rule':style_rule,'style_tags':style_tags,'bg_share':min_bluegrass}
            st.session_state.active_occasion=new_name.strip()
            changed()
            st.success('Occasion preset saved. Save the shared workspace or download JSON.')
    if active!='Custom' and st.button('Delete this occasion preset'):
        presets.pop(active,None); st.session_state.active_occasion='Custom';changed();changed();st.rerun()

    def eligible_song(song):
        occasions={v.casefold() for v in song.get('occasions',[])}
        styles={v.casefold() for v in song.get('styles',[])}
        if selected_tags and not occasions.intersection({v.casefold() for v in selected_tags}):return False
        if christmas=='Exclude' and 'christmas' in occasions:return False
        if christmas=='Only Christmas' and 'christmas' not in occasions:return False
        selected_style_set={v.casefold() for v in style_tags}
        if style_rule=='Include selected styles' and selected_style_set and not styles.intersection(selected_style_set):return False
        if style_rule=='Exclude selected styles' and styles.intersection(selected_style_set):return False
        return True
    eligible=[j for j,entry in enumerate(songs) if eligible_song(entry)]
    st.caption(f'{len(eligible)} of {len(songs)} repertoire entries match these restrictions; only entries with known durations are automatically scheduled.')
    st.subheader('3 · Choose a starting point and must-include songs')
    st.caption('Keep the running order of a previous setlist. Mark songs Keep, Replace or Drop. Unchanged songs stay in their exact positions; Must include can fill replacement slots.')
    previous=st.session_state.setdefault('setlist_history', [])
    base_choices=['Start fresh', 'Use current draft'] + [f"History {i+1}: {c.get('title','Concert')} ({c.get('date','date unknown')})" for i,c in enumerate(previous)]
    base_choice=st.selectbox('Starting point', base_choices, key='planning_base_choice')
    # Keep a snapshot of the draft when selected as a base, instead of letting
    # each generated result become the new base on every Streamlit rerun.
    if st.session_state.get('_base_selected') != base_choice:
        st.session_state['_base_selected'] = base_choice
        st.session_state['_base_draft_snapshot'] = [list(p.get('songs', [])) for p in st.session_state.get('sets', [])]
    base_history=None
    if base_choice.startswith('History '):
        try: base_history=previous[int(base_choice.split(':',1)[0].split()[1])-1]
        except (ValueError, IndexError): base_history=None
    st.caption('Required song selections override occasion restrictions and are never silently discarded. Unknown durations may cause inaccurate timing.')
    st.subheader('3 · Build your sets')
    n=st.number_input('Number of sets',1,8,max(1,len(st.session_state.sets) or 2),step=1)
    if n != len(st.session_state.sets): changed()
    while len(st.session_state.sets)<n: st.session_state.sets.append({'name':f'Set {len(st.session_state.sets)+1}','songs':[],'duration':40,'buffer':20,'covers':2,'start':'Energetic','end':'Energetic'})
    st.session_state.sets=st.session_state.sets[:n]
    for si,plan in enumerate(st.session_state.sets):
        prior_settings={k:plan.get(k) for k in ('name','duration','buffer','covers','start','end')}
        with st.container(border=True):
            st.markdown(f'### Set {si+1}')
            plan['name']=st.text_input('Set name',plan['name'],key=f'setname{si}')
            a,b,c=st.columns(3)
            plan['duration']=a.number_input('Target set length (minutes)',min_value=5,max_value=240,value=int(plan['duration']),key=f'duration{si}')
            plan['buffer']=b.number_input('Buffer between songs (seconds)',min_value=0,max_value=300,value=int(plan['buffer']),step=5,key=f'buffer{si}')
            plan['covers']=c.number_input('Desired number of covers',min_value=0,max_value=100,value=int(plan['covers']),key=f'covers{si}')
            a,b=st.columns(2)
            plan['start']=a.selectbox('Opening mood',MOODS,index=MOODS.index(plan['start']),key=f'start{si}')
            plan['end']=b.selectbox('Ending mood',MOODS,index=MOODS.index(plan['end']),key=f'end{si}')
            if any(plan.get(k)!=v for k,v in prior_settings.items()):
                changed()
            # A previous concert contributes an optional/keep/remove decision for each song.
            if base_choice == 'Use current draft':
                snapshot=st.session_state.get('_base_draft_snapshot', [])
                base_indices=list(snapshot[si]) if si < len(snapshot) else []
            elif base_history and si < len(base_history.get('sets', [])):
                base_indices=[]
                for entry in base_history['sets'][si].get('songs', []):
                    idx=resolve_historical_song(entry,songs)
                    if idx is not None:
                        base_indices.append(idx)
            else:
                base_indices=[]
            # Strict template mode. A previous setlist is an ordered, immutable
            # reference; every untouched position is preserved during generation.
            decisions=[]
            specific_replacements={}
            if base_history and si < len(base_history.get('sets', [])):
                old_entries=base_history['sets'][si].get('songs', [])
                missing=[entry.get('title', '(unnamed)') for entry in old_entries
                         if resolve_historical_song(entry, songs) is None]
                if missing:
                    st.error('Some songs in this historical set cannot be matched to the current repertoire: '
                             + ', '.join(missing) + '. Add or rename these songs before regenerating; '
                             'the app will not silently change the original running order.')
            else:
                missing=[]
            if base_choice != 'Start fresh' and not base_indices:
                st.warning('The selected base has no matching songs for this set. '
                           'Generation is disabled to avoid creating an unrelated random setlist.')
            if base_indices:
                st.write('**Fixed previous running order — Keep retains its exact position**')
                st.caption('Only choose Replace for a slot you want to change. '
                           'Drop removes that slot. No other songs are reordered.')
                source_id=(base_history.get('id') or base_choice) if base_history else base_choice
                for pos, idx in enumerate(base_indices):
                    c1,c2=st.columns([3,2])
                    c1.write(f'**{pos+1}. {songs[idx]["title"]}**')
                    action=c2.selectbox('Action', ['Keep','Replace','Drop'],
                        key=f'fixed_action_{source_id}_{si}_{pos}_{songs[idx].get("id",idx)}',
                        label_visibility='collapsed')
                    decisions.append(action)
                    if action == 'Replace':
                        candidates=[j for j in range(len(songs)) if j not in base_indices]
                        selection=st.selectbox(
                            f'Replacement for #{pos+1} ({songs[idx]["title"]})',
                            options=[None]+candidates,
                            format_func=lambda j:'Automatic (similar duration)' if j is None else songs[j]['title'],
                            key=f'fixed_replacement_{source_id}_{si}_{pos}')
                        if selection is not None:
                            specific_replacements[pos]=selection
            must_include=st.multiselect('Must include in this set (also works without a base)',
                options=list(range(len(songs))),format_func=lambda i:songs[i]['title'],
                key=f'must_include_{si}',help='If starting from a previous set, new must-includes fill replacement slots before being appended.')
            if must_include:
                st.caption('Must include: '+', '.join(songs[i]['title'] for i in must_include))
            base_blocked=(base_choice != 'Start fresh' and not base_indices) or bool(missing)
            if st.button('🔒 Update draft — preserve base order' if base_indices else '🎲 Generate new draft',
                         key=f'generate{si}', disabled=base_blocked):
                used=[k for other in st.session_state.sets[:si] for k in other['songs']]
                if base_indices:
                    generated,warnings=preserve_previous_order(
                        songs,base_indices,decisions,replacement_choices=specific_replacements,
                        must_include=must_include,eligible=eligible,used=used,
                        target_minutes=plan['duration'],buffer_seconds=plan['buffer'])
                else:
                    generated,warnings=generate_constrained_set(
                        songs,plan['duration'],plan['buffer'],plan['covers'],plan['start'],plan['end'],
                        used=used,eligible=eligible,required=must_include,
                        min_bluegrass_fraction=min_bluegrass/100)
                if base_indices:
                    # Verify every kept song remains present in the same relative
                    # order; never present a random set as a preserved template.
                    kept=[idx for idx,action in zip(base_indices,decisions) if action=='Keep']
                    kept_set=set(kept)
                    preserved=[idx for idx in generated if idx in kept_set]
                    if preserved != kept:
                        st.error('Order verification failed. The old draft was left unchanged. '
                                 'Please check for duplicate songs across sets.')
                        st.stop()
                plan['songs']=generated
                st.session_state[f'planning_warnings_{si}']=warnings
                changed();st.rerun()
            for warning in st.session_state.get(f'planning_warnings_{si}',[]):
                st.warning(warning)
            if not any(seconds(s) for s in songs):st.info('Enter song durations in section 1 to enable automatic planning.')
            if plan['songs']:
                stats=calculate(songs,plan['songs'],plan['buffer'])
                st.write(f"**Total {clock(stats['total'])} / {plan['duration']}:00** · Music {clock(stats['music'])} · Buffers {clock(stats['buffers'])} · Covers {stats['covers']} · Originals {stats['originals']}")
                bluegrass_count=sum('bluegrass' in {t.casefold() for t in songs[j].get('styles',[])} for j in plan['songs'])
                if min_bluegrass and bluegrass_count/len(plan['songs']) < min_bluegrass/100:
                    st.warning(f'Bluegrass target not met: {bluegrass_count}/{len(plan["songs"])} songs ({100*bluegrass_count/len(plan["songs"]):.0f}%) vs {min_bluegrass}%. Add more eligible Bluegrass titles or relax the restrictions.')
                diff=plan['duration']*60-stats['total']
                st.caption(f"{'Remaining' if diff>=0 else 'Over target'}: {clock(abs(diff))}. Cover target is a preference, not an absolute constraint.")
                for pos,idx in enumerate(list(plan['songs'])):
                    song=songs[idx]
                    col=st.columns([0.5,4,1,0.7,0.7,0.7])
                    col[0].write(f'{pos+1}.')
                    col[1].write(f"**{song['title']}** · {song.get('vocalist','')} · {song.get('mood','')} · {song.get('origin','Cover')}")
                    col[2].write(clock(seconds(song)))
                    if col[3].button('↑',key=f'up{si}_{pos}',disabled=pos==0):
                        plan['songs'][pos-1],plan['songs'][pos]=plan['songs'][pos],plan['songs'][pos-1];changed();st.rerun()
                    if col[4].button('↓',key=f'dn{si}_{pos}',disabled=pos==len(plan['songs'])-1):
                        plan['songs'][pos+1],plan['songs'][pos]=plan['songs'][pos],plan['songs'][pos+1];changed();st.rerun()
                    if col[5].button('✕',key=f'rm{si}_{pos}'):
                        plan['songs'].pop(pos);changed();st.rerun()
            chosen=set(plan['songs'])
            choices=[i for i,s in enumerate(songs) if i not in chosen and i in eligible]
            if choices:
                selected=st.selectbox('Add a song manually',options=choices,format_func=lambda i:f"{songs[i]['title']} — {clock(seconds(songs[i]))}",key=f'addchoice{si}')
                if st.button('Add to this set',key=f'add{si}'):
                    plan['songs'].append(selected);changed();st.rerun()
    st.subheader('4 · Export setlist / order the Songbook')
    st.success(
        f"✅ Word exporter loaded: {SETLIST_WORD_VERSION}"
    )
    st.caption('Setlist print version: 2026-12-07 · optional numbering enabled')
    all_indices=[i for plan in st.session_state.sets for i in plan['songs']]
    st.caption('Word Songbook export follows the exact set order above. A song played twice is included twice. Songs not on the setlist are omitted.')
    if all_indices:
        concert_title=st.text_input('Concert / event title for printed setlist',value='Setlist',key='concert_title_word')
        include_times=st.checkbox('Include song durations in printed setlist',value=False,key='show_duration_word')
        show_numbers=st.checkbox('Show song order numbers in printed setlist',value=True,key='show_numbers_word',help='Uncheck for an unnumbered setlist, easier to reorder by hand after printing.')
        st.caption('Word colors: Original = black, Cover = green, Christmas/event = red (event tag takes priority).')
        available_event_tags=sorted({str(tag) for song in songs for tag in song.get('occasions',[]) if tag},key=str.casefold)
        default_event_tags=[tag for tag in available_event_tags if tag.casefold()=='christmas']
        event_tags=st.multiselect('Event occasions to print in red',available_event_tags,
                                  default=default_event_tags,key='setlist_print_event_tags',
                                  help='For example Christmas or Wedding. Christmas is always red when tagged.')
        printable=export_setlist_word(songs, st.session_state.sets, concert_title, include_times,
                                      event_tags=event_tags, show_numbers=show_numbers)
        st.download_button('🖨️ Download printable setlist (Word · numbered or unnumbered)', printable, file_name=('Setlist_numbered.docx' if show_numbers else 'Setlist_without_numbers.docx'),mime='application/vnd.openxmlformats-officedocument.wordprocessingml.document')
        out=io.BytesIO();export_docx([songs[i] for i in all_indices],heading='SETLIST SONGBOOK') .save(out)
        st.download_button('📄 Export Songbook in setlist order',out.getvalue(),file_name='Setlist_ordered_songbook.docx')
        rows=[]
        for p in st.session_state.sets:
            for j,i in enumerate(p['songs'],1):
                s=songs[i];rows.append({'Set':p['name'],'Order':j,'Title':s['title'],'Duration':clock(seconds(s)),'Origin':s.get('origin','Cover'),'Vocalist':s.get('vocalist',''),'Mood':s.get('mood',''),'Occasions':', '.join(s.get('occasions',[]))})
        output=io.StringIO();w=csv.DictWriter(output,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
        st.download_button('📋 Export setlist CSV',output.getvalue().encode('utf-8-sig'),file_name='setlist.csv',mime='text/csv')
    history_panel(songs)
    state={'songs':songs,'sets':st.session_state.sets,'occasion_presets':st.session_state.occasion_presets,'setlist_history':st.session_state.get('setlist_history',[])}
    st.download_button('💾 Save songs + setlists as JSON',json.dumps(state,ensure_ascii=False,indent=2),file_name='bluegrass_project.json',mime='application/json')
