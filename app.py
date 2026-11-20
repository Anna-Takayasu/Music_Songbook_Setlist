
import io
import json
import re
import uuid
from copy import deepcopy
from pathlib import Path

import streamlit as st

from songbook import (
    export_docx,
    import_docx,
    synth_preview,
    preview_html,
)
from transpose import KEYS, parse_key, transpose_song


# ============================================================
# 1. APP CONFIGURATION
# ============================================================

st.set_page_config(
    page_title="Bluegrass Songbook & Setlist",
    page_icon="🎻",
    layout="wide",
)

APP_DIR = Path(__file__).parent

WORKSPACE_KEYS = (
    "songs",
    "sets",
    "occasion_presets",
    "setlist_history",
)

STORAGE_OPTIONS = [
    "Local JSON",
    "Google Drive",
    "Supabase",
]


# ============================================================
# 2. WORKSPACE DATA
# ============================================================

def empty_workspace():
    """Return an empty workspace without demo entries."""
    return {
        "songs": [],
        "sets": [],
        "occasion_presets": {},
        "setlist_history": [],
    }


def new_song_id():
    return str(uuid.uuid4())


def normalize_song(song):
    """Ensure a song has a stable ID and standard fields."""
    song = deepcopy(song)

    if not song.get("id"):
        song["id"] = new_song_id()

    song.setdefault("title", "Untitled song")
    song.setdefault("artist", "")
    song.setdefault("key", "G")
    song.setdefault("kind", "Song")
    song.setdefault("capo", "None")
    song.setdefault("bpm", "")
    song.setdefault("notes", "")
    song.setdefault("structure", "")
    song.setdefault("lyrics", "")
    song.setdefault("lyrics_layout", "Auto")
    song.setdefault("duration_seconds", 0)
    song.setdefault("origin", "Cover")
    song.setdefault("vocalist", "")
    song.setdefault("mood", "Medium")
    song.setdefault("sections", [])

    return song


def normalize_workspace(data):
    """
    Support the older song-list JSON and the newer
    complete-workspace JSON format.
    """
    if isinstance(data, list):
        data = {"songs": data}

    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object or song list.")

    if not isinstance(data.get("songs", []), list):
        raise ValueError("'songs' must be a list.")

    result = empty_workspace()
    result["songs"] = [
        normalize_song(s)
        for s in data.get("songs", [])
        if isinstance(s, dict)
    ]

    result["sets"] = data.get("sets", [])
    result["occasion_presets"] = data.get(
        "occasion_presets", {}
    )

    result["setlist_history"] = data.get(
        "setlist_history",
        data.get("history", []),
    )

    if not isinstance(result["sets"], list):
        result["sets"] = []

    if not isinstance(result["occasion_presets"], dict):
        result["occasion_presets"] = {}

    if not isinstance(result["setlist_history"], list):
        result["setlist_history"] = []

    return result


def initialize_state():
    """Start with an empty library, never automatic demos."""

    if "songs" not in st.session_state:
        for key, value in empty_workspace().items():
            st.session_state[key] = value

    for key, value in empty_workspace().items():
        if key not in st.session_state:
            st.session_state[key] = value

    if "edit" not in st.session_state:
        st.session_state.edit = -1

    if "storage_mode" not in st.session_state:
        st.session_state.storage_mode = "Local JSON"

    if "workspace_name" not in st.session_state:
        st.session_state.workspace_name = "My Band"

    if "workspace_loaded" not in st.session_state:
        st.session_state.workspace_loaded = False

    if "workspace_dirty" not in st.session_state:
        st.session_state.workspace_dirty = False

    # Stable IDs for newly edited song records
    st.session_state.songs = [
        normalize_song(s)
        for s in st.session_state.songs
    ]


def workspace_data():
    """Collect all workspace data for a full JSON backup."""
    return {
        "format_version": 2,
        "workspace_name": st.session_state.workspace_name,
        "songs": deepcopy(st.session_state.songs),
        "sets": deepcopy(st.session_state.sets),
        "occasion_presets": deepcopy(
            st.session_state.occasion_presets
        ),
        "setlist_history": deepcopy(
            st.session_state.setlist_history
        ),
    }


def apply_workspace(data):
    """Replace the current workspace completely."""
    result = normalize_workspace(data)

    for key in WORKSPACE_KEYS:
        st.session_state[key] = result[key]

    if isinstance(data, dict):
        st.session_state.workspace_name = data.get(
            "workspace_name",
            st.session_state.workspace_name,
        )

    st.session_state.edit = -1
    st.session_state.workspace_loaded = True
    st.session_state.workspace_dirty = True


def merge_workspace(data):
    """
    Merge songs by ID or title.
    Keep existing songs if there is a duplicate.
    Append non-duplicate historical concerts.
    """
    imported = normalize_workspace(data)

    existing_ids = {
        s.get("id")
        for s in st.session_state.songs
    }

    existing_titles = {
        s.get("title", "").strip().casefold()
        for s in st.session_state.songs
    }

    added = 0

    for song in imported["songs"]:
        title_key = song["title"].strip().casefold()

        if (
            song.get("id") not in existing_ids
            and title_key not in existing_titles
        ):
            st.session_state.songs.append(song)
            existing_ids.add(song["id"])
            existing_titles.add(title_key)
            added += 1

    # Preserve current draft sets when merging.
    # Historical concerts are merged by ID if available,
    # otherwise by their complete serialized content.
    old_history = st.session_state.setlist_history

    known = {
        json.dumps(item, sort_keys=True, ensure_ascii=False)
        for item in old_history
    }

    for item in imported["setlist_history"]:
        signature = json.dumps(
            item, sort_keys=True, ensure_ascii=False
        )
        if signature not in known:
            old_history.append(item)
            known.add(signature)

    # New preset names are added; existing presets are kept.
    for name, preset in imported["occasion_presets"].items():
        st.session_state.occasion_presets.setdefault(
            name, preset
        )

    st.session_state.workspace_loaded = True
    st.session_state.workspace_dirty = True

    return added


def mark_changed():
    st.session_state.workspace_dirty = True


initialize_state()


# ============================================================
# 3. STORAGE SELECTION
# ============================================================

def storage_settings():
    st.header("Workspace settings")

    st.text_input(
        "Band / workspace name",
        key="workspace_name",
    )

    st.selectbox(
        "Storage provider",
        STORAGE_OPTIONS,
        key="storage_mode",
    )

    mode = st.session_state.storage_mode

    if mode == "Local JSON":
        st.success("Local JSON mode is available.")

        st.write(
            "Your changes are held in this app session. "
            "Download a JSON backup to keep them."
        )

        st.warning(
            "On Streamlit Community Cloud, session data "
            "is not permanent. Download a backup before "
            "closing the app."
        )

    elif mode == "Google Drive":
        st.info(
            "Google Drive mode is planned but not yet connected."
        )

        st.write(
            "This will require Google authentication and "
            "a Drive storage module. Selecting it does not "
            "currently synchronize or save data."
        )

    elif mode == "Supabase":
        st.info(
            "Supabase mode is planned but not yet connected."
        )

        st.write(
            "This will require Supabase authentication, "
            "database tables and membership-based permissions. "
            "Selecting it does not currently save data."
        )

    st.divider()
    st.subheader("Full workspace backup")

    st.download_button(
        "Download complete workspace JSON",
        data=json.dumps(
            workspace_data(),
            ensure_ascii=False,
            indent=2,
        ),
        file_name="songbook_complete_workspace.json",
        mime="application/json",
        use_container_width=True,
    )

    st.caption(
        "This backup includes songs, setlists, "
        "occasion presets and concert history."
    )


# ============================================================
# 4. JSON IMPORT / EXPORT
# ============================================================

def library_sidebar():
    st.header("Library")

    st.caption(
        f"Workspace: {st.session_state.workspace_name}"
    )

    st.write(
        f"Songs: **{len(st.session_state.songs)}**"
    )

    if st.session_state.workspace_dirty:
        st.warning("Changes not yet backed up to JSON.")

    # ---- Word import ----

    incoming = st.file_uploader(
        "Import existing Word sheet (.docx)",
        type=["docx"],
        key="word_import",
    )

    if incoming is not None:
        if st.button("Import DOCX"):
            try:
                imported = import_docx(
                    io.BytesIO(incoming.getvalue())
                )

                existing = {
                    s["title"].strip().casefold()
                    for s in st.session_state.songs
                }

                added = 0

                for song in imported:
                    title = song.get(
                        "title", ""
                    ).strip().casefold()

                    if title and title not in existing:
                        st.session_state.songs.append(
                            normalize_song(song)
                        )
                        existing.add(title)
                        added += 1

                mark_changed()

                st.success(
                    f"Imported {added} new song entries."
                )

                st.rerun()

            except Exception as exc:
                st.error(f"Word import failed: {exc}")

    # ---- JSON import ----

    st.divider()

    json_file = st.file_uploader(
        "Import saved workspace (.json)",
        type=["json"],
        key="json_import",
    )

    import_mode = st.radio(
        "JSON import behavior",
        [
            "Replace current workspace",
            "Merge repertoire and history",
        ],
        index=0,
    )

    if json_file is not None:
        if import_mode == "Replace current workspace":
            st.warning(
                "Replace removes all current songs, "
                "demo entries, draft sets, presets and history "
                "from this session before importing."
            )

        if st.button("Import JSON", type="primary"):
            try:
                data = json.loads(
                    json_file.getvalue().decode("utf-8")
                )

                if import_mode == "Replace current workspace":
                    apply_workspace(data)
                    st.success(
                        "Workspace replaced. No old demo "
                        "songs were retained."
                    )
                else:
                    count = merge_workspace(data)
                    st.success(
                        f"Merged {count} new songs."
                    )

                st.rerun()

            except Exception as exc:
                st.error(f"JSON import failed: {exc}")

    # ---- Backup ----

    st.divider()

    backup = json.dumps(
        workspace_data(),
        ensure_ascii=False,
        indent=2,
    )

    st.download_button(
        "💾 Download complete JSON backup",
        data=backup,
        file_name="songbook_workspace.json",
        mime="application/json",
        use_container_width=True,
    )

    st.download_button(
        "Download songs only (JSON)",
        data=json.dumps(
            st.session_state.songs,
            ensure_ascii=False,
            indent=2,
        ),
        file_name="bluegrass_songs.json",
        mime="application/json",
        use_container_width=True,
    )

    # ---- Word export ----

    if st.session_state.songs:
        try:
            output = io.BytesIO()

            export_docx(
                st.session_state.songs
            ).save(output)

            st.download_button(
                "📄 Export Word songbook",
                data=output.getvalue(),
                file_name="Bluegrass_Songbook.docx",
                mime=(
                    "application/vnd.openxmlformats-officedocument."
                    "wordprocessingml.document"
                ),
                use_container_width=True,
            )

        except Exception as exc:
            st.error(f"Word export failed: {exc}")

    st.divider()

    st.caption(
        "Chord format: one chord token = two beats. "
        "Example: G G C D. Use '-' to hold a chord. "
        "Use [2/4] for a shortened measure."
    )


# ============================================================
# 5. SONGBOOK EDITOR
# ============================================================

def new_song():
    return normalize_song({
        "title": "New song",
        "artist": "",
        "key": "G",
        "kind": "Song",
        "capo": "None",
        "bpm": "",
        "notes": "",
        "structure": "",
        "lyrics": "",
        "lyrics_layout": "Auto",
        "duration_seconds": 0,
        "origin": "Cover",
        "vocalist": "",
        "mood": "Medium",
        "sections": [
            {
                "name": "Verse",
                "chords": "G G C D",
            }
        ],
    })


def sorted_song_indices(sort):
    indices = list(
        range(len(st.session_state.songs))
    )

    songs = st.session_state.songs

    if sort == "Songs A–Z, then instrumentals A–Z":
        indices.sort(
            key=lambda i: (
                songs[i].get("kind") == "Instrumental",
                songs[i].get("title", "").casefold(),
            )
        )

    elif sort == "All titles A–Z":
        indices.sort(
            key=lambda i: songs[i]
            .get("title", "")
            .casefold()
        )

    elif sort == "Instrumentals first":
        indices.sort(
            key=lambda i: (
                songs[i].get("kind") != "Instrumental",
                songs[i].get("title", "").casefold(),
            )
        )

    return indices


def render_song_editor(i):
    if not 0 <= i < len(st.session_state.songs):
        st.write(
            "Select a song on the left to edit chords, "
            "lyrics and structure."
        )
        return

    song = st.session_state.songs[i]

    st.subheader("Edit arrangement")

    # ========================================================
    # Transposition
    # ========================================================

    with st.expander(
        "🎼 Transpose all chords",
        expanded=True,
    ):
        st.caption(
            "Transpose the complete chord chart. "
            "Minor, seventh and slash chords are supported."
        )

        detected = parse_key(song.get("key", ""))

        source_default = (
            detected[0] + detected[1]
            if detected
            else ""
        )

        col1, col2 = st.columns(2)

        source = col1.text_input(
            "Current sounding key",
            value=source_default,
            key=f"sourcekey{i}",
        )

        target = col2.selectbox(
            "New sounding key",
            KEYS,
            index=(
                KEYS.index(source_default)
                if source_default in KEYS
                else 0
            ),
            key=f"targetkey{i}",
        )

        if st.button(
            "Transpose this song",
            key=f"transpose{i}",
        ):
            try:
                updated = transpose_song(
                    song,
                    target,
                    source_key=source,
                )

                updated["id"] = song["id"]

                st.session_state.songs[i] = updated

                # Reset chord editor widget values.
                for j in range(
                    len(song.get("sections", []))
                ):
                    st.session_state.pop(
                        f"c{i}_{j}",
                        None,
                    )

                mark_changed()

                st.success(
                    f"Transposed from {source} to {target}."
                )

                st.rerun()

            except ValueError as exc:
                st.error(str(exc))

        st.caption(
            "The capo position is preserved. "
            "Changing the sounding key transposes the "
            "chord shapes as well."
        )

    # ========================================================
    # Main editing form
    # ========================================================

    with st.form(f"editform{i}"):

        title = st.text_input(
            "Title",
            value=song.get("title", ""),
        )

        artist = st.text_input(
            "Artist / version",
            value=song.get("artist", ""),
        )

        a, b, c, d = st.columns(4)

        key = a.text_input(
            "Key / shapes",
            value=song.get("key", ""),
        )

        kind = b.selectbox(
            "Category",
            ["Song", "Instrumental"],
            index=(
                1
                if song.get("kind") == "Instrumental"
                else 0
            ),
        )

        capo = c.text_input(
            "Capo",
            value=str(song.get("capo", "None")),
        )

        bpm = d.text_input(
            "BPM",
            value=str(song.get("bpm", "")),
        )

        structure = st.text_area(
            "Playing order / structure",
            value=song.get("structure", ""),
            height=72,
        )

        notes = st.text_area(
            "Notes",
            value=song.get("notes", ""),
            height=65,
        )

        st.markdown(
            "**Sections — one chord per two-beat box**"
        )

        sections = []

        for j, part in enumerate(
            song.get("sections", [])
        ):
            st.markdown(f"**Section {j + 1}**")

            col1, col2 = st.columns([1, 3])

            section_name = col1.text_input(
                "Name",
                value=part.get("name", ""),
                key=f"n{i}_{j}",
            )

            chords = col2.text_area(
                "Chord boxes",
                value=part.get("chords", ""),
                key=f"c{i}_{j}",
                height=110,
            )

            sections.append({
                "name": section_name,
                "chords": chords,
            })

        lyrics = st.text_area(
            "Lyrics (paste your own copy)",
            value=song.get("lyrics", ""),
            height=160,
            help=(
                "Use **bold** or "
                "[color=blue]colored text[/color]."
            ),
        )

        st.caption(
            "Formatting: **bold words**, "
            "[color=red]red words[/color], "
            "[color=#1565C0]custom blue[/color]."
        )

        layouts = [
            "Auto",
            "Two columns",
            "One column",
        ]

        current_layout = song.get(
            "lyrics_layout", "Auto"
        )

        lyrics_layout = st.selectbox(
            "Word lyrics layout",
            layouts,
            index=(
                layouts.index(current_layout)
                if current_layout in layouts
                else 0
            ),
        )

        saved = st.form_submit_button(
            "💾 Save changes",
            type="primary",
        )

        if saved:
            song.update({
                "title": title,
                "artist": artist,
                "key": key,
                "kind": kind,
                "capo": capo,
                "bpm": bpm,
                "structure": structure,
                "notes": notes,
                "sections": sections,
                "lyrics": lyrics,
                "lyrics_layout": lyrics_layout,
            })

            mark_changed()

            st.success("Changes saved in the current session.")
            st.rerun()

    # ========================================================
    # Preview
    # ========================================================

    with st.expander(
        "👁 Preview chord sheet and lyrics",
        expanded=True,
    ):
        try:
            st.html(preview_html(song))
        except Exception as exc:
            st.error(
                f"Could not generate preview: {exc}"
            )

    # ========================================================
    # Audio preview
    # ========================================================

    try:
        audio_name = re.sub(
            r"[^a-zA-Z0-9_-]",
            "_",
            song.get("title", "song"),
        )

        st.download_button(
            "▶ Download chord audio preview (WAV)",
            data=synth_preview(song),
            file_name=f"{audio_name}_preview.wav",
            mime="audio/wav",
        )

    except Exception as exc:
        st.warning(
            f"Audio preview unavailable: {exc}"
        )

    # ========================================================
    # Song actions
    # ========================================================

    c1, c2, c3 = st.columns(3)

    if c1.button("Add section"):
        song.setdefault("sections", []).append({
            "name": "New section",
            "chords": "G G C D",
        })

        mark_changed()
        st.rerun()

    if c2.button("Duplicate song"):
        clone = deepcopy(song)

        clone["id"] = new_song_id()
        clone["title"] += " (copy)"

        st.session_state.songs.append(clone)

        st.session_state.edit = (
            len(st.session_state.songs) - 1
        )

        mark_changed()
        st.rerun()

    with c3.popover("Delete song"):
        st.warning(
            "Delete this song from the current repertoire?"
        )

        if st.button(
            "Confirm delete",
            type="primary",
            key=f"confirm_delete_{i}",
        ):
            st.session_state.songs.pop(i)
            st.session_state.edit = -1

            mark_changed()
            st.rerun()


def render_songbook():
    st.title("🎻 Bluegrass Songbook Builder")

    st.caption(
        "Edit, transpose and preview chord sheets. "
        "Each chord token represents two beats."
    )

    sort = st.selectbox(
        "View order",
        [
            "Songs A–Z, then instrumentals A–Z",
            "All titles A–Z",
            "Instrumentals first",
            "Original / entry order",
        ],
    )

    if st.button("＋ Add new song"):
        st.session_state.songs.append(
            new_song()
        )

        st.session_state.edit = (
            len(st.session_state.songs) - 1
        )

        mark_changed()
        st.rerun()

    indices = sorted_song_indices(sort)

    left, right = st.columns([1, 2])

    with left:
        if not indices:
            st.info(
                "Your repertoire is empty. Add a song "
                "or import Word / JSON data."
            )

        for i in indices:
            song = st.session_state.songs[i]

            icon = (
                "🎻"
                if song.get("kind") == "Instrumental"
                else "🎤"
            )

            label = (
                f"{icon} {song.get('title', '')} "
                f"({song.get('key', '')})"
            )

            if st.button(
                label,
                key=f"open{i}",
                use_container_width=True,
            ):
                st.session_state.edit = i
                st.rerun()

    with right:
        render_song_editor(
            st.session_state.edit
        )


# ============================================================
# 6. MAIN NAVIGATION
# ============================================================

with st.sidebar:
    st.title("🎻 Songbook & Setlist")

    mode = st.radio(
        "Start here",
        [
            "Songbook",
            "Setlist",
            "Settings",
        ],
    )

    st.divider()

    if mode == "Songbook":
        library_sidebar()

    st.divider()

    st.caption(
        f"Storage: {st.session_state.storage_mode}"
    )


# ============================================================
# 7. PAGE ROUTING
# ============================================================

if mode == "Settings":
    storage_settings()

elif mode == "Setlist":
    from setlist_ui import render

    render()

elif mode == "Songbook":
    render_songbook()
