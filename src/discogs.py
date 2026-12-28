import time
from dataclasses import dataclass
from threading import Lock
from typing import Any, Callable
from urllib.parse import quote

import requests

API_ROOT = "https://api.discogs.com"
USER_AGENT = "DiscogsSorter/2.0 +https://github.com/Jeroen7V/DiscogsSorter"


class DiscogsError(Exception):
    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class CollectionData:
    folders: list[dict[str, Any]]
    fields: list[dict[str, Any]]
    releases: list[dict[str, Any]]


class RequestThrottle:
    def __init__(
        self,
        interval: float = 1.1,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ):
        self.interval = interval
        self.sleep = sleep
        self.monotonic = monotonic
        self.lock = Lock()
        self.next_request = 0.0

    def wait(self) -> None:
        with self.lock:
            delay = self.next_request - self.monotonic()
            if delay > 0:
                self.sleep(delay)
            self.next_request = self.monotonic() + self.interval

    def backoff(self, delay: float) -> None:
        with self.lock:
            self.next_request = max(
                self.next_request, self.monotonic() + delay
            )


default_throttle = RequestThrottle()


class DiscogsClient:
    page_size = 100
    max_rate_limit_retries = 3
    timeout = 30

    def __init__(
        self,
        token: str,
        session: requests.Session | None = None,
        throttle: RequestThrottle | None = None,
    ):
        if not token or not token.strip():
            raise ValueError("A Discogs personal access token is required.")
        self.session = session or requests.Session()
        self.session.headers.update(
            {
                "Authorization": f"Discogs token={token.strip()}",
                "User-Agent": USER_AGENT,
                "Accept": "application/vnd.discogs.v2.discogs+json",
            }
        )
        self.throttle = throttle or default_throttle

    def __enter__(self) -> "DiscogsClient":
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def close(self) -> None:
        self.session.close()

    @staticmethod
    def _retry_delay(response: requests.Response) -> float:
        try:
            return max(1.0, float(response.headers.get("Retry-After", "60")))
        except ValueError:
            return 60.0

    @staticmethod
    def _error_message(status_code: int) -> str:
        messages = {
            401: (
                "Discogs rejected the personal access token. "
                "Check the token and try again."
            ),
            403: (
                "Discogs denied access. Use a token belonging to the collection owner."
            ),
            404: "The Discogs user or collection could not be found.",
            429: "The Discogs rate limit is still active. Wait a minute and try again.",
        }
        if status_code in messages:
            return messages[status_code]
        if status_code >= 500:
            return "Discogs is temporarily unavailable. Please try again later."
        return f"Discogs returned an unexpected HTTP {status_code} response."

    def _get(
        self, path: str, params: dict[str, int] | None = None
    ) -> dict[str, Any]:
        for attempt in range(self.max_rate_limit_retries + 1):
            self.throttle.wait()
            try:
                response = self.session.get(
                    f"{API_ROOT}{path}", params=params, timeout=self.timeout
                )
            except requests.RequestException as error:
                raise DiscogsError(
                    "Could not connect to Discogs. Check your network and try again."
                ) from error

            if response.status_code == 429:
                self.throttle.backoff(self._retry_delay(response))
                if attempt < self.max_rate_limit_retries:
                    continue
                raise DiscogsError(self._error_message(429), 429)
            if not 200 <= response.status_code < 300:
                raise DiscogsError(
                    self._error_message(response.status_code), response.status_code
                )
            try:
                payload = response.json()
            except ValueError as error:
                raise DiscogsError(
                    "Discogs returned an invalid JSON response."
                ) from error
            if not isinstance(payload, dict):
                raise DiscogsError("Discogs returned an invalid response.")
            return payload
        raise DiscogsError("Discogs rate limit retry failed.", 429)

    @staticmethod
    def _items(payload: dict[str, Any], key: str) -> list[dict[str, Any]]:
        items = payload.get(key)
        if not isinstance(items, list) or not all(
            isinstance(item, dict) for item in items
        ):
            raise DiscogsError(f"Discogs returned an invalid {key} response.")
        return items

    def get_collection(self, username: str) -> CollectionData:
        username = username.strip()
        if not username:
            raise ValueError("A Discogs username is required.")
        user_path = quote(username, safe="")
        folders = self._items(
            self._get(f"/users/{user_path}/collection/folders"), "folders"
        )
        fields = self._items(
            self._get(f"/users/{user_path}/collection/fields"), "fields"
        )

        releases: list[dict[str, Any]] = []
        page = 1
        while True:
            payload = self._get(
                f"/users/{user_path}/collection/folders/0/releases",
                params={"page": page, "per_page": self.page_size},
            )
            releases.extend(self._items(payload, "releases"))
            pagination = payload.get("pagination")
            if not isinstance(pagination, dict):
                raise DiscogsError("Discogs returned invalid pagination data.")
            try:
                pages = int(pagination.get("pages", page))
            except (TypeError, ValueError) as error:
                raise DiscogsError(
                    "Discogs returned invalid pagination data."
                ) from error
            if pages < 0:
                raise DiscogsError("Discogs returned invalid pagination data.")
            if page >= pages:
                break
            page += 1

        return CollectionData(folders=folders, fields=fields, releases=releases)
