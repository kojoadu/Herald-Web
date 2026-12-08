from __future__ import annotations

from unittest.mock import Mock

import pytest

from services.catalog import CatalogService


def test_search_uses_lightweight_catalog_rpc():
    client = Mock()
    client.rpc.return_value = [{"id": "song", "title": "Song", "total_count": 1}]
    catalog = CatalogService(client)

    result = catalog.search(
        "grace",
        language="English",
        denomination="Methodist",
        hymn_book="Methodist Hymn Book",
        sort="denomination",
    )

    assert result[0]["id"] == "song"
    client.rpc.assert_called_once_with(
        "search_cloud_song_catalog",
        {
            "p_query": "grace",
            "p_language": "English",
            "p_denomination": "Methodist",
            "p_hymn_book": "Methodist Hymn Book",
            "p_sort": "denomination",
            "p_limit": 100,
            "p_offset": 0,
        },
    )


def test_catalog_batches_are_bounded():
    catalog = CatalogService(Mock())

    with pytest.raises(ValueError, match="between 1 and 200"):
        catalog.songs_by_ids([])


def test_all_filtered_ids_paginates_until_total_count():
    client = Mock()
    client.rpc.side_effect = [
        [{"id": "0", "total_count": 3}, {"id": "1", "total_count": 3}],
        [{"id": "2", "total_count": 3}],
    ]
    catalog = CatalogService(client)

    assert catalog.all_filtered_ids("grace") == ["0", "1", "2"]
