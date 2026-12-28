# DiscogsSorter

![Build and Push](https://github.com/Jeroen7V/DiscogsSorter/workflows/Build%20and%20Push/badge.svg)

Sort and filter a Discogs collection in HTML or export it as CSV. All collection fields returned by Discogs are included as sortable columns. A field named `SORT_GENRE`, `Sort Genre`, or `Sort-Genre` also populates the dedicated sort-genre filter.

Data provided by [Discogs](https://www.discogs.com/).

## Run with Docker

```sh
docker build -t discogs-sorter .
docker run --rm -p 8000:8000 discogs-sorter
```

Open [http://localhost:8000](http://localhost:8000), enter your Discogs username and a [personal access token](https://www.discogs.com/settings/developers), then choose HTML or CSV. The token authenticates only its owner, so it must belong to the user whose private collection or fields are being read.

Tokens are submitted in POST bodies, are not written to disk or logs by the application, and are never rendered back into the page. Responses containing collection data use `Cache-Control: no-store`. Do not put tokens in bookmarks, query strings, or source control.

For a single-user deployment, the token can instead be read from the `DISCOGS_TOKEN` environment variable. Provide it through a root-only environment file rather than the image or a shell command:

```sh
docker run --rm -p 8000:8000 --env-file /path/to/root-only-discogs-sorter.env discogs-sorter
```

The environment file contains `DISCOGS_TOKEN=<token>` and must not be committed.

## Discogs API behavior

The application follows the current Discogs API requirements:

- Authenticates with `Authorization: Discogs token=...` and identifies itself with a unique `User-Agent`.
- Reads folder `0` (All), the folder list, and the collection-field definitions.
- Requests at most 100 releases per page and follows the response pagination until every instance has been retrieved.
- Reads custom values from each instance's `notes` entries and matches their `field_id` to the field definitions.
- Shares a request throttle across clients to stay below 60 requests per minute and applies `Retry-After` backoff to HTTP 429 responses.
- Uses HTTPS timeouts and presents authentication, authorization, not-found, rate-limit, and upstream errors in the UI.

Large collections require multiple requests and can therefore take several minutes.

## Development

Python 3.12 or newer is recommended.

```sh
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
PYTHONPATH=src python -m unittest discover -s tests -v
uvicorn --app-dir src --host 127.0.0.1 --port 8000 main:app
```

The tests use simulated Discogs responses and do not need a token or network access.
