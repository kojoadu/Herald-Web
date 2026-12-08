from __future__ import annotations

from typing import Any
import uuid

from models import SongDraft

from .supabase import SupabaseClient


class CatalogService:
    COLUMNS = (
        "id,owner_id,title,author,ccli_number,language,denomination,hymn_book,"
        "hymn_number,content,revision,status,created_at,updated_at"
    )
    MAX_SEARCH_RESULTS = 200

    def __init__(self, client: SupabaseClient):
        self.client = client

    def search(
        self,
        query: str = "",
        *,
        language: str | None = None,
        denomination: str | None = None,
        hymn_book: str | None = None,
        sort: str = "title",
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        return self.client.rpc(
            "search_cloud_song_catalog",
            {
                "p_query": " ".join(query.split()) or None,
                "p_language": language,
                "p_denomination": denomination,
                "p_hymn_book": hymn_book,
                "p_sort": sort,
                "p_limit": max(1, min(limit, self.MAX_SEARCH_RESULTS)),
                "p_offset": max(0, offset),
            },
        )

    def facets(self) -> list[dict[str, Any]]:
        return self.client.rpc("get_cloud_song_facets", {})

    def songs_by_ids(self, song_ids: list[str]) -> list[dict[str, Any]]:
        if not 1 <= len(song_ids) <= self.MAX_SEARCH_RESULTS:
            raise ValueError("Select between 1 and 200 songs.")
        return self.client.rpc("get_cloud_songs_by_ids", {"p_song_ids": song_ids})

    def all_filtered_ids(
        self,
        query: str = "",
        *,
        language: str | None = None,
        denomination: str | None = None,
        hymn_book: str | None = None,
        sort: str = "title",
        maximum: int = 2000,
    ) -> list[str]:
        ids: list[str] = []
        offset = 0
        while offset < maximum:
            rows = self.search(
                query,
                language=language,
                denomination=denomination,
                hymn_book=hymn_book,
                sort=sort,
                limit=self.MAX_SEARCH_RESULTS,
                offset=offset,
            )
            if not rows:
                break
            ids.extend(str(row["id"]) for row in rows)
            total = int(rows[0].get("total_count") or len(rows))
            offset += len(rows)
            if offset >= min(total, maximum):
                break
        return ids[:maximum]

    def get(self, song_id: str) -> dict[str, Any] | None:
        rows = self.client.rest(
            "GET",
            "cloud_songs",
            params={"select": self.COLUMNS, "id": f"eq.{song_id}", "limit": 1},
        )
        return rows[0] if rows else None

    def upload(self, draft: SongDraft, expected_revision: int = 0) -> dict[str, Any]:
        uuid.UUID(draft.song_id)
        if expected_revision < 0:
            raise ValueError("Expected revision cannot be negative.")
        return self.client.rpc(
            "upsert_cloud_song",
            {
                "p_song_id": draft.song_id,
                "p_expected_revision": expected_revision,
                "p_title": draft.title,
                "p_author": draft.author,
                "p_ccli_number": draft.ccli_number,
                "p_language": draft.language,
                "p_denomination": draft.denomination,
                "p_hymn_book": draft.hymn_book,
                "p_hymn_number": draft.hymn_number,
                "p_content": draft.content,
            },
        )
