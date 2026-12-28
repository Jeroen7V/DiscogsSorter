import unittest

import requests

from discogs import USER_AGENT, DiscogsClient, DiscogsError, RequestThrottle


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


class FakeResponse:
    def __init__(self, payload, status_code=200, headers=None):
        self.payload = payload
        self.status_code = status_code
        self.headers = headers or {}

    def json(self):
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.headers = {}
        self.calls = []
        self.closed = False

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, params, timeout))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    def close(self):
        self.closed = True


class DiscogsClientTests(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()

    def make_client(self, responses, request_interval=0, throttle=None):
        session = FakeSession(responses)
        throttle = throttle or RequestThrottle(
            interval=request_interval,
            sleep=self.clock.sleep,
            monotonic=self.clock.monotonic,
        )
        client = DiscogsClient(
            "test-token", session=session, throttle=throttle
        )
        return client, session

    def test_collection_uses_current_auth_and_paginates(self):
        client, session = self.make_client(
            [
                FakeResponse({"folders": [{"id": 0, "name": "All"}]}),
                FakeResponse({"fields": [{"id": 4, "name": "Shelf"}]}),
                FakeResponse(
                    {
                        "pagination": {"page": 1, "pages": 2},
                        "releases": [{"instance_id": 1}],
                    }
                ),
                FakeResponse(
                    {
                        "pagination": {"page": 2, "pages": 2},
                        "releases": [{"instance_id": 2}],
                    }
                ),
            ]
        )

        collection = client.get_collection("user name")

        self.assertEqual(len(collection.releases), 2)
        self.assertEqual(collection.fields[0]["name"], "Shelf")
        self.assertEqual(session.headers["Authorization"], "Discogs token=test-token")
        self.assertEqual(session.headers["User-Agent"], USER_AGENT)
        self.assertTrue(
            session.calls[0][0].endswith("/users/user%20name/collection/folders")
        )
        self.assertIsNone(session.calls[0][1])
        self.assertIsNone(session.calls[1][1])
        self.assertEqual(
            [call[1] for call in session.calls[2:]],
            [
                {"page": 1, "per_page": 100},
                {"page": 2, "per_page": 100},
            ],
        )
        for url, params, timeout in session.calls:
            self.assertNotIn("test-token", url)
            self.assertNotIn("token", params or {})
            self.assertEqual(timeout, 30)

    def test_clients_sharing_a_throttle_are_rate_limited_together(self):
        throttle = RequestThrottle(
            interval=1.1,
            sleep=self.clock.sleep,
            monotonic=self.clock.monotonic,
        )
        first_client, _ = self.make_client(
            [FakeResponse({"ok": True})], throttle=throttle
        )
        second_client, _ = self.make_client(
            [FakeResponse({"ok": True})], throttle=throttle
        )

        first_client._get("/first")
        second_client._get("/second")

        self.assertEqual(len(self.clock.sleeps), 1)
        self.assertAlmostEqual(self.clock.sleeps[0], 1.1)

    def test_rate_limit_response_is_retried_after_header_delay(self):
        client, session = self.make_client(
            [
                FakeResponse({}, status_code=429, headers={"Retry-After": "2"}),
                FakeResponse({"ok": True}),
            ]
        )

        payload = client._get("/limited")

        self.assertEqual(payload, {"ok": True})
        self.assertEqual(self.clock.sleeps, [2.0])
        self.assertEqual(len(session.calls), 2)

    def test_persistent_rate_limit_raises_friendly_error(self):
        client, _ = self.make_client(
            [FakeResponse({}, status_code=429) for _ in range(4)]
        )

        with self.assertRaises(DiscogsError) as raised:
            client._get("/limited")

        self.assertEqual(raised.exception.status_code, 429)
        self.assertIn("Wait a minute", str(raised.exception))

    def test_authentication_error_does_not_expose_token(self):
        client, _ = self.make_client([FakeResponse({}, status_code=401)])

        with self.assertRaises(DiscogsError) as raised:
            client._get("/private")

        self.assertEqual(raised.exception.status_code, 401)
        self.assertNotIn("test-token", str(raised.exception))

    def test_invalid_json_and_network_errors_are_wrapped(self):
        invalid_client, _ = self.make_client([FakeResponse(ValueError("invalid"))])
        network_client, _ = self.make_client([requests.ConnectionError("offline")])

        with self.assertRaises(DiscogsError):
            invalid_client._get("/invalid")
        with self.assertRaises(DiscogsError):
            network_client._get("/offline")

    def test_missing_pagination_is_not_silently_accepted(self):
        client, _ = self.make_client(
            [
                FakeResponse({"folders": []}),
                FakeResponse({"fields": []}),
                FakeResponse({"releases": []}),
            ]
        )

        with self.assertRaises(DiscogsError):
            client.get_collection("user")


if __name__ == "__main__":
    unittest.main()
