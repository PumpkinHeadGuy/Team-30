from re import search
import unittest
from unittest.mock import Mock, patch
from urllib import response

from requests.api import get

import server


class SpotifyAlbumSummaryTests(unittest.TestCase):
    @patch("server.spotify_access_token", return_value="test-token")
    @patch("server.requests.get")
    def test_fetches_album_summary_and_sums_runtime_across_pages(self, get, _access_token):
        album_response = Mock()
        album_response.status_code = 200
        album_response.json.return_value = {
            "album_type": "album",
            "release_date": "2020-05-01",
            "release_date_precision": "day",
        }
        first_page = Mock()
        first_page.status_code = 200
        first_page.json.return_value = {
            "items": [{
                "track_number": 1,
                "disc_number": 1,
                "name": "First Track",
                "duration_ms": 187000,
            }],
            "total": 2,
        }
        second_page = Mock()
        second_page.status_code = 200
        second_page.json.return_value = {
            "items": [{
                "track_number": 2,
                "disc_number": 1,
                "name": "Second Track",
                "duration_ms": 241000,
            }],
            "total": 2,
        }
        get.side_effect = [album_response, first_page, second_page]

        summary = server.spotify_album_summary("4aawyAB9vmqN3uQ7FjRGTy")

        self.assertEqual(summary, {
            "album_type": "album",
            "release_date": "2020-05-01",
            "release_date_precision": "day",
            "total_tracks": 2,
            "total_runtime_ms": 428000,
            "tracks": [
                {
                    "track_number": 1,
                    "disc_number": 1,
                    "name": "First Track",
                    "duration_ms": 187000,
                },
                {
                    "track_number": 2,
                    "disc_number": 1,
                    "name": "Second Track",
                    "duration_ms": 241000,
                },
            ],
        })
        self.assertEqual(
            [call.kwargs["params"] for call in get.call_args_list],
            [
                {"market": "US"},
                {"limit": 50, "market": "US", "offset": 0},
                {"limit": 50, "market": "US", "offset": 1},
            ],
        )

    @patch("server.requests.get")
    def test_rejects_malformed_album_id(self, get):
        with self.assertRaises(ValueError):
            server.spotify_album_summary("invalid-id")
        get.assert_not_called()

    @patch(
        "server.spotify_album_summary",
        return_value={
            "album_type": "album",
            "release_date": "2020-05-01",
            "release_date_precision": "day",
            "total_tracks": 2,
            "total_runtime_ms": 428000,
            "tracks": [
                {
                    "track_number": 1,
                    "disc_number": 1,
                    "name": "First Track",
                    "duration_ms": 187000,
                },
                {
                    "track_number": 2,
                    "disc_number": 1,
                    "name": "Second Track",
                    "duration_ms": 241000,
                },
            ],
        },
    )
    def test_album_summary_endpoint_returns_summary_at_root(self, get_summary):
        handler = server.Server.__new__(server.Server)
        handler.send_json = Mock()
        handler.log_error = Mock()

        handler.album_summary({"id": ["4aawyAB9vmqN3uQ7FjRGTy"]})

        handler.send_json.assert_called_once_with(
            200,
            {
                "album_type": "album",
                "release_date": "2020-05-01",
                "release_date_precision": "day",
                "total_tracks": 2,
                "total_runtime_ms": 428000,
                "tracks": [
                    {
                        "track_number": 1,
                        "disc_number": 1,
                        "name": "First Track",
                        "duration_ms": 187000,
                    },
                    {
                        "track_number": 2,
                        "disc_number": 1,
                        "name": "Second Track",
                        "duration_ms": 241000,
                    },
                ],
            },
        )

    @patch("server.spotify_access_token", return_value="test-token")
    @patch("server.requests.get")
    def test_search_results_include_precise_release_date(self, get, _access_token):
        response = Mock()
        response.status_code = 200
        response.json.return_value = {
            "albums": {
                "items": [{
                    "id": "4aawyAB9vmqN3uQ7FjRGTy",
                    "name": "Test Album",
                    "artists": [{"name": "Test Artist"}],
                    "release_date": "2020-05-01",
                    "release_date_precision": "day",
                    "images": [],
                    "external_urls": {},
                }]
            }
        }
        get.return_value = response

        albums, total = server.search_spotify_albums("Test Album", limit = 9, offset = 0)

        self.assertEqual(albums[0]["release_year"], "2020")
        self.assertEqual(albums[0]["release_date"], "2020-05-01")
        self.assertEqual(albums[0]["release_date_precision"], "day")
        self.assertEqual(get.call_args.kwargs["params"]["limit"], 9)

    @patch("server.spotify_access_token", return_value="test-token")
    @patch("server.requests.get")
    def test_spotify_search_requests_ten_albums(self, get, _access_token):
        response = Mock()
        response.status_code = 200
        response.json.return_value = {
            "albums": {
                "items": [{
                    "id": f"album-{index}",
                    "name": f"Album {index}",
                    "artists": [{"name": "Test Artist"}],
                    "images": [],
                    "external_urls": {},
                } for index in range(10)]
            }
        }
        get.return_value = response

        albums, total = server.search_spotify_albums("popular", limit=10, offset=0)

        self.assertEqual(len(albums), 10)
        self.assertEqual(get.call_args.kwargs["params"]["limit"], 10)

    @patch("server.search_spotify_albums", return_value=([{"id": "album-1"}] * 10, 10))
    def test_album_search_endpoint_accepts_ten_results(self, search):
        handler = server.Server.__new__(server.Server)
        handler.send_json = Mock()
        handler.log_error = Mock()

        handler.search_albums({"q": ["popular"], "limit": ["10"]})

        search.assert_called_once_with("popular", limit=10, offset=0)
        handler.send_json.assert_called_once_with(
            200, {"albums": [{"id": "album-1"}] * 10, "total": 10, "offset": 0}
        )

    @patch("server.search_spotify_albums")
    def test_album_search_endpoint_rejects_limit_above_ten(self, search):
        handler = server.Server.__new__(server.Server)
        handler.send_json = Mock()
        handler.log_error = Mock()

        handler.search_albums({"q": ["popular"], "limit": ["11"]})

        search.assert_not_called()
        handler.send_json.assert_called_once_with(
            400, {"error": "Pagination out of range"}
        )


if __name__ == "__main__":
    unittest.main()
