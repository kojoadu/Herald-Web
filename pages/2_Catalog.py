from __future__ import annotations

from dataclasses import replace
import io
import json
import re
import zipfile

import streamlit as st

from models import parse_song_export, song_as_download
from models.payloads import ValidationError
from services.catalog import CatalogService
from services.moderation import ModerationService
from services.supabase import SupabaseError
from ui import configured_client, require_auth, show_error, song_lyrics


st.set_page_config(page_title="Song catalog · Herald", page_icon="🎶", layout="wide")
st.title("Song catalog")
client = require_auth(configured_client())
catalog = CatalogService(client)


def facet_options(rows: list[dict], facet: str) -> list[tuple[str, str | None]]:
    options: list[tuple[str, str | None]] = [("All", None)]
    for row in rows:
        if row.get("facet") != facet:
            continue
        value = row.get("value")
        value = str(value) if value is not None else ""
        label = f"Unclassified ({row.get('song_count', 0)})" if not value else f"{value} ({row.get('song_count', 0)})"
        options.append((label, value))
    return options


def option_label(option: tuple[str, str | None]) -> str:
    return option[0]


def safe_filename(title: str) -> str:
    value = re.sub(r"[^A-Za-z0-9._-]+", "_", title.strip())
    return (value.strip("._") or "song") + ".json"


def make_song_zip(song_ids: list[str]) -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for offset in range(0, len(song_ids), 200):
            for index, song in enumerate(catalog.songs_by_ids(song_ids[offset : offset + 200])):
                archive.writestr(
                    safe_filename(f"{song['title']}-{song['id']}"),
                    song_as_download(song["content"]),
                )
    return output.getvalue()


try:
    facets = catalog.facets()
except SupabaseError as exc:
    show_error(exc)
    st.stop()

languages = facet_options(facets, "language")
denominations = facet_options(facets, "denomination")
hymn_books = facet_options(facets, "hymn_book")
sorts = {
    "Title": "title",
    "Author": "author",
    "Language": "language",
    "Denomination": "denomination",
    "Hymn book": "hymn_book",
    "Recently updated": "updated_desc",
}

search_tab, upload_tab = st.tabs(["Browse and download", "Upload"])
with search_tab:
    with st.form("catalog_filters"):
        query = st.text_input(
            "Search",
            placeholder="Title, lyrics, author, CCLI, language, denomination, or hymn book",
        )
        filter_columns = st.columns(4)
        with filter_columns[0]:
            language = st.selectbox("Language", languages, format_func=option_label)
        with filter_columns[1]:
            denomination = st.selectbox("Denomination", denominations, format_func=option_label)
        with filter_columns[2]:
            hymn_book = st.selectbox("Hymn book", hymn_books, format_func=option_label)
        with filter_columns[3]:
            sort = st.selectbox("Sort by", list(sorts), index=0)
        submitted = st.form_submit_button("Apply filters", type="primary")

    filter_values = {
        "query": query,
        "language": language[1],
        "denomination": denomination[1],
        "hymn_book": hymn_book[1],
        "sort": sorts[sort],
    }
    if submitted or "catalog_results" not in st.session_state:
        try:
            songs = catalog.search(**filter_values, limit=200)
            st.session_state.catalog_results = songs
            st.session_state.catalog_filter_values = filter_values
            st.session_state.pop("catalog_selected_zip", None)
            st.session_state.pop("catalog_filtered_zip", None)
        except SupabaseError as exc:
            show_error(exc)
            st.stop()

    songs = st.session_state.catalog_results
    active_filters = st.session_state.catalog_filter_values
    if not songs:
        st.info("No published songs match these filters.")
    else:
        total = int(songs[0].get("total_count") or len(songs))
        st.caption(f"Showing {len(songs)} of {total} matching songs.")
        table = [
            {
                "Sync": False,
                "Title": song["title"],
                "Author": song.get("author") or "—",
                "Language": song.get("language") or "—",
                "Denomination": song.get("denomination") or "—",
                "Hymn book": (
                    " ".join(
                        filter(
                            None,
                            [song.get("hymn_book"), song.get("hymn_number")],
                        )
                    )
                    or "—"
                ),
                "ID": str(song["id"]),
            }
            for song in songs
        ]
        edited = st.data_editor(
            table,
            hide_index=True,
            use_container_width=True,
            disabled=["Title", "Author", "Language", "Denomination", "Hymn book", "ID"],
            column_config={
                "Sync": st.column_config.CheckboxColumn("Sync", help="Choose this song for a batch download."),
                "ID": None,
            },
            key="catalog_selection",
        )
        selected_ids = [str(row["ID"]) for row in edited if row["Sync"]]
        st.caption(f"{len(selected_ids)} selected.")

        preview_labels = [f"{song['title']} — {song.get('author') or 'Unknown author'}" for song in songs]
        preview_index = st.selectbox("Preview", range(len(songs)), format_func=lambda i: preview_labels[i])
        selected = songs[preview_index]
        try:
            full_song = catalog.songs_by_ids([str(selected["id"])])[0]
        except (SupabaseError, IndexError) as exc:
            show_error(exc)
            st.stop()
        st.subheader(full_song["title"])
        metadata = st.columns(5)
        metadata[0].caption(f"Author: {full_song.get('author') or '—'}")
        metadata[1].caption(f"Language: {full_song.get('language') or '—'}")
        metadata[2].caption(f"Denomination: {full_song.get('denomination') or '—'}")
        metadata[3].caption(
            f"Hymn: {full_song.get('hymn_book') or '—'} {full_song.get('hymn_number') or ''}".strip()
        )
        metadata[4].caption(f"Revision: {full_song['revision']}")
        st.text(song_lyrics(full_song["content"]))
        try:
            st.download_button(
                "Download this Herald song JSON",
                data=song_as_download(full_song["content"]),
                file_name=safe_filename(full_song["title"]),
                mime="application/json",
            )
        except ValidationError as exc:
            show_error(exc)

        action_columns = st.columns(2)
        with action_columns[0]:
            if st.button("Prepare selected ZIP", disabled=not selected_ids):
                try:
                    st.session_state.catalog_selected_zip = make_song_zip(selected_ids)
                    st.success(f"Prepared {len(selected_ids)} selected songs.")
                except (SupabaseError, ValidationError, ValueError) as exc:
                    show_error(exc)
            if st.session_state.get("catalog_selected_zip"):
                st.download_button(
                    "Download selected songs",
                    data=st.session_state.catalog_selected_zip,
                    file_name="Herald-selected-songs.zip",
                    mime="application/zip",
                )
        with action_columns[1]:
            if st.button(f"Prepare all {total} filtered songs"):
                try:
                    ids = catalog.all_filtered_ids(**active_filters, maximum=2000)
                    st.session_state.catalog_filtered_zip = make_song_zip(ids)
                    st.success(f"Prepared {len(ids)} filtered songs.")
                except (SupabaseError, ValidationError, ValueError) as exc:
                    show_error(exc)
            if st.session_state.get("catalog_filtered_zip"):
                st.download_button(
                    "Download all filtered songs",
                    data=st.session_state.catalog_filtered_zip,
                    file_name="Herald-filtered-songs.zip",
                    mime="application/zip",
                )

        with st.expander("Report this song"):
            reason = st.selectbox("Reason", ("copyright", "incorrect", "inappropriate", "duplicate", "other"))
            details = st.text_area("Details", max_chars=4000)
            if st.button("Submit report"):
                try:
                    ModerationService(client).report_song(str(full_song["id"]), reason, details)
                    st.success("Report submitted to moderators.")
                except (ValueError, SupabaseError) as exc:
                    show_error(exc)

with upload_tab:
    st.info("Upload only material you own or have permission to use.")
    uploaded = st.file_uploader("Herald song JSON", type=["json"])
    if uploaded:
        try:
            draft = parse_song_export(uploaded.getvalue())
            metadata_columns = st.columns(4)
            with metadata_columns[0]:
                upload_language = st.text_input("Language", value=draft.language or "", max_chars=80)
            with metadata_columns[1]:
                upload_denomination = st.text_input(
                    "Denomination", value=draft.denomination or "", max_chars=120
                )
            with metadata_columns[2]:
                upload_hymn_book = st.text_input("Hymn book", value=draft.hymn_book or "", max_chars=160)
            with metadata_columns[3]:
                upload_hymn_number = st.text_input(
                    "Hymn number", value=draft.hymn_number or "", max_chars=40
                )
            rights = st.checkbox("I have permission to upload this song.")
            existing_song_id = st.text_input("Existing cloud song ID (for an edit; otherwise leave blank)")
            if rights and st.button("Upload song", type="primary"):
                content = dict(draft.content)
                content.update(
                    {
                        "language": upload_language.strip() or None,
                        "denomination": upload_denomination.strip() or None,
                        "hymnBook": upload_hymn_book.strip() or None,
                        "hymnNumber": upload_hymn_number.strip() or None,
                    }
                )
                draft = replace(
                    draft,
                    language=upload_language.strip() or None,
                    denomination=upload_denomination.strip() or None,
                    hymn_book=upload_hymn_book.strip() or None,
                    hymn_number=upload_hymn_number.strip() or None,
                    content=content,
                )
                expected_revision = 0
                if existing_song_id.strip():
                    current = catalog.get(existing_song_id.strip())
                    if not current:
                        raise ValueError("The existing song could not be found.")
                    expected_revision = int(current["revision"])
                    draft = replace(draft, song_id=str(current["id"]))
                    draft.content["id"] = current["id"]
                result = catalog.upload(draft, expected_revision)
                st.success(f"Uploaded {result['title']} at revision {result['revision']}.")
        except (ValidationError, ValueError, SupabaseError) as exc:
            show_error(exc)
    with st.expander("Expected JSON shape"):
        st.code(
            json.dumps(
                {
                    "id": "optional UUID",
                    "title": "Amazing Grace",
                    "author": "John Newton",
                    "ccliNumber": "22025",
                    "language": "English",
                    "denomination": "Methodist",
                    "hymnBook": "Methodist Hymn Book",
                    "hymnNumber": "287",
                    "sections": [
                        {"type": "Verse", "number": 1, "customLabel": None, "text": "Amazing grace…"}
                    ],
                    "arrangement": ["V1"],
                },
                indent=2,
            ),
            language="json",
        )
