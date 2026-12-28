import asyncio
import csv
import io
import unittest
from urllib.parse import urlencode
from unittest.mock import patch

from fastapi import HTTPException, Request

from discogs import CollectionData, DiscogsError
from main import (
    fetch_collection,
    get_fields,
    get_html,
    parse_collection,
    post_html,
    read_form,
    write_csv,
)


def collection_data():
    return CollectionData(
        folders=[{"id": 1, "name": "Main"}, {"id": 2, "name": "Compact discs"}],
        fields=[
            {"id": 1, "name": "Media Condition"},
            {"id": 4, "name": "Sort-Genre"},
            {"id": 5, "name": "Shelf_Location"},
        ],
        releases=[
            {
                "instance_id": 10,
                "folder_id": 1,
                "notes": [
                    {"field_id": 1, "value": "Mint (M)"},
                    {"field_id": 4, "value": "Jazz"},
                    {"field_id": 5, "value": "A_1"},
                ],
                "basic_information": {
                    "title": "Blue",
                    "artists": [
                        {"name": "Artist One", "join": "&"},
                        {"name": "Artist Two", "join": ""},
                    ],
                    "formats": [
                        {
                            "name": "Vinyl",
                            "descriptions": ['12"', "LP", "Album", "33 ⅓ RPM"],
                        }
                    ],
                },
            },
            {
                "instance_id": 11,
                "folder_id": 2,
                "notes": [
                    {"field_id": 4, "value": "Blues"},
                    {"field_id": 5, "value": "B 2"},
                ],
                "basic_information": {
                    "title": "Amber",
                    "artists": [{"name": "CD Artist", "join": ""}],
                    "formats": [{"name": "CD", "descriptions": ["Album"]}],
                },
            },
        ],
    )


def make_request(method="POST", form=None, query_string=b""):
    body = urlencode(form or {}).encode() if method == "POST" else b""
    headers = []
    if method == "POST":
        headers.append((b"content-type", b"application/x-www-form-urlencoded"))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": "/",
        "raw_path": b"/",
        "query_string": query_string,
        "headers": headers,
        "client": ("testclient", 123),
        "server": ("testserver", 80),
    }
    delivered = False

    async def receive():
        nonlocal delivered
        if not delivered:
            delivered = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    return Request(scope, receive)


class CollectionParsingTests(unittest.TestCase):
    def setUp(self):
        self.collection = parse_collection(collection_data())

    def test_all_collection_fields_and_format_details_are_mapped(self):
        vinyl, compact_disc = self.collection.releases

        self.assertEqual([vinyl.title, compact_disc.title], ["Blue", "Amber"])
        self.assertEqual(vinyl.artist, "Artist One & Artist Two")
        self.assertEqual(vinyl.size, '12"')
        self.assertEqual(vinyl.speed, "33 ⅓ RPM")
        self.assertEqual(vinyl.type, "Album")
        self.assertEqual(vinyl.sort_genre, "Jazz")
        self.assertEqual(
            vinyl.custom_fields,
            {1: "Mint (M)", 4: "Jazz", 5: "A_1"},
        )
        self.assertEqual(compact_disc.size, "CD")
        self.assertEqual(compact_disc.speed, "")
        self.assertEqual(compact_disc.custom_fields[1], "")

    def test_missing_optional_values_do_not_drop_release(self):
        data = CollectionData(
            folders=[],
            fields=[],
            releases=[
                {"basic_information": {"title": "Untitled"}},
                {"instance_id": 12, "basic_information": None},
            ],
        )

        collection = parse_collection(data)

        self.assertEqual(len(collection.releases), 2)
        self.assertEqual(
            [release.title for release in collection.releases], ["", "Untitled"]
        )
        self.assertTrue(
            all(release.custom_fields == {} for release in collection.releases)
        )

    def test_filters_are_unique_and_blank_values_sort_last(self):
        fields = get_fields(self.collection.releases)

        self.assertEqual(fields["folders"], ["Compact discs", "Main"])
        self.assertEqual(fields["formats"], ['12"', "CD"])
        self.assertEqual(fields["genres"], ["Blues", "Jazz"])

    def test_csv_contains_custom_columns_without_writing_a_file(self):
        rows = list(
            csv.reader(
                io.StringIO(
                    write_csv(self.collection.releases, self.collection.fields)
                )
            )
        )

        self.assertEqual(
            rows[0],
            [
                "folder",
                "size",
                "type",
                "genre",
                "artist",
                "title",
                "speed",
                "Media Condition",
                "Shelf_Location",
            ],
        )
        self.assertEqual(rows[1][-2:], ["Mint (M)", "A_1"])
        self.assertEqual(rows[2][-2:], ["", "B 2"])

    def test_injected_client_is_used(self):
        class Client:
            def get_collection(self, username):
                self.username = username
                return collection_data()

        client = Client()
        collection = fetch_collection("collector", "unused", client=client)

        self.assertEqual(client.username, "collector")
        self.assertEqual(len(collection.releases), 2)


class RouteTests(unittest.TestCase):
    def setUp(self):
        self.collection = parse_collection(collection_data())

    def test_html_uses_post_token_without_reflecting_it(self):
        request = make_request(
            form={"user": "collector", "user_token": "secret-token", "type": "HTML"}
        )
        with patch("main.fetch_collection", return_value=self.collection) as fetch:
            response = asyncio.run(post_html(request))

        body = response.body.decode()
        fetch.assert_called_once_with("collector", "secret-token")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("secret-token", body)
        self.assertIn('data-sort="custom-field-5"', body)
        self.assertIn('class="custom-field-5"', body)
        self.assertIn("A_1", body)
        self.assertIn("Data provided by", body)
        self.assertIn("https://www.discogs.com/user/collector/collection", body)

    def test_csv_is_returned_directly(self):
        request = make_request(
            form={"user": "collector", "user_token": "secret-token", "type": "CSV"}
        )
        with patch("main.fetch_collection", return_value=self.collection):
            response = asyncio.run(post_html(request))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.headers["content-disposition"],
            'attachment; filename="releases.csv"',
        )
        self.assertIn("Shelf_Location", response.body.decode())

    def test_discogs_errors_are_rendered_without_token(self):
        request = make_request(
            form={"user": "collector", "user_token": "secret-token", "type": "HTML"}
        )
        with patch(
            "main.fetch_collection",
            side_effect=DiscogsError("Discogs rejected the token.", 401),
        ):
            response = asyncio.run(post_html(request))

        self.assertEqual(response.status_code, 401)
        self.assertIn("Discogs rejected the token.", response.body.decode())
        self.assertNotIn("secret-token", response.body.decode())

    def test_legacy_query_string_token_is_ignored(self):
        request = make_request(
            method="GET",
            query_string=b"user=collector&user_token=secret-token&type=HTML",
        )

        response = asyncio.run(get_html(request))

        self.assertEqual(response.status_code, 200)
        self.assertNotIn("secret-token", response.body.decode())
        self.assertNotIn("releases-table", response.body.decode())

    def test_form_parser_rejects_excess_fields(self):
        request = make_request(
            form={"user": "u", "user_token": "t", "type": "HTML", "extra": "x"}
        )

        with self.assertRaises(HTTPException) as raised:
            asyncio.run(read_form(request))

        self.assertEqual(raised.exception.status_code, 400)


if __name__ == "__main__":
    unittest.main()
