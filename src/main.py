import asyncio
import csv
import io
import os
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from discogs import CollectionData, DiscogsClient, DiscogsError

BASE_DIR = Path(__file__).resolve().parent
app = FastAPI()
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=BASE_DIR / "templates")


class Release(BaseModel):
    title: str = ""
    artist: str = ""
    size: str = ""
    speed: str = ""
    type: str = ""
    sort_genre: str = ""
    folder: str = ""
    custom_fields: dict[int, str] = Field(default_factory=dict)


class CollectionField(BaseModel):
    id: int
    name: str


@dataclass(frozen=True)
class Collection:
    releases: list[Release]
    fields: list[CollectionField]


def normalize_field_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.casefold()).strip("_")


def sortable_custom_fields(
    fields: list[CollectionField],
) -> list[CollectionField]:
    return [
        field
        for field in fields
        if normalize_field_name(field.name) != "sort_genre"
    ]


def _unique(values: list[str]) -> list[str]:
    return list(dict.fromkeys(value for value in values if value))


def _parse_formats(info: dict[str, Any]) -> tuple[str, str, str]:
    sizes: list[str] = []
    speeds: list[str] = []
    descriptions_seen: list[str] = []
    formats = info.get("formats")
    if not isinstance(formats, list):
        formats = []

    for format_info in formats:
        if not isinstance(format_info, dict):
            continue
        name = format_info.get("name")
        name = name if isinstance(name, str) else ""
        descriptions = format_info.get("descriptions")
        if not isinstance(descriptions, list):
            descriptions = []
        descriptions = [
            description
            for description in descriptions
            if isinstance(description, str)
        ]
        descriptions_seen.extend(descriptions)

        if name == "CD":
            sizes.append("CD")
        elif name and name != "Vinyl":
            sizes.append(name)
        elif name == "Vinyl" and not any('"' in item for item in descriptions):
            sizes.append("Vinyl")

        for description in descriptions:
            if '"' in description:
                sizes.append(description)
            if description.endswith("RPM"):
                speeds.append(description[:-3].strip())

    size = " / ".join(_unique(sizes))
    speed_values = _unique(speeds)
    speed = " / ".join(f"{value} RPM" for value in speed_values)
    description_set = set(descriptions_seen)

    if "Maxi-Single" in description_set:
        release_type = "Maxi-Single"
    elif "EP" in description_set:
        release_type = "EP"
    elif "Single" in description_set:
        release_type = "Single"
    elif description_set.intersection({"LP", "Album", "Compilation"}):
        release_type = "Album"
    elif size == "CD":
        release_type = "Album"
    elif size == '7"':
        release_type = "Single"
    elif size in {'12"', '10"'}:
        release_type = "Maxi-Single" if speed == "45 RPM" else "Album"
    else:
        release_type = ""

    return size, speed, release_type


def _parse_artist(info: dict[str, Any]) -> str:
    parts: list[str] = []
    artists = info.get("artists")
    if not isinstance(artists, list):
        return ""
    for artist in artists:
        if not isinstance(artist, dict):
            continue
        name = artist.get("name")
        join = artist.get("join")
        if isinstance(name, str) and name.strip():
            parts.append(name.strip())
        if isinstance(join, str) and join.strip():
            parts.append(join.strip())
    return " ".join(parts)


def parse_collection(data: CollectionData) -> Collection:
    folders = {
        folder.get("id"): folder.get("name", "")
        for folder in data.folders
        if isinstance(folder.get("id"), int)
        and isinstance(folder.get("name"), str)
    }
    fields = [
        CollectionField(id=field["id"], name=field["name"])
        for field in data.fields
        if isinstance(field.get("id"), int)
        and isinstance(field.get("name"), str)
        and field["name"].strip()
    ]
    releases: list[Release] = []

    for item in data.releases:
        info = item.get("basic_information")
        if not isinstance(info, dict):
            info = {}
        title = info.get("title")
        size, speed, release_type = _parse_formats(info)
        notes = item.get("notes")
        if not isinstance(notes, list):
            notes = []
        custom_fields: dict[int, str] = {}
        for note in notes:
            if not isinstance(note, dict):
                continue
            field_id = note.get("field_id")
            value = note.get("value")
            if isinstance(field_id, int) and not isinstance(field_id, bool):
                if isinstance(value, str):
                    custom_fields[field_id] = value
                elif value is None:
                    custom_fields[field_id] = ""
                else:
                    custom_fields[field_id] = str(value)

        sort_genre = ""
        for field in fields:
            if normalize_field_name(field.name) == "sort_genre":
                sort_genre = custom_fields.get(field.id, "")
                break

        releases.append(
            Release(
                title=title if isinstance(title, str) else "",
                artist=_parse_artist(info),
                size=size,
                speed=speed,
                type=release_type,
                sort_genre=sort_genre,
                folder=folders.get(item.get("folder_id"), ""),
                custom_fields={
                    field.id: custom_fields.get(field.id, "") for field in fields
                },
            )
        )

    releases.sort(
        key=lambda release: (
            release.size.casefold(),
            release.sort_genre.casefold(),
            release.artist.casefold(),
            release.title.casefold(),
        )
    )
    return Collection(releases=releases, fields=fields)


def fetch_collection(
    p_user: str, p_token: str, client: DiscogsClient | None = None
) -> Collection:
    if client is not None:
        return parse_collection(client.get_collection(p_user))
    with DiscogsClient(p_token) as discogs_client:
        return parse_collection(discogs_client.get_collection(p_user))


def get_fields(p_releases: list[Release]) -> dict[str, list[str]]:
    values = {
        "folders": {release.folder for release in p_releases},
        "formats": {release.size for release in p_releases},
        "types": {release.type for release in p_releases},
        "genres": {release.sort_genre for release in p_releases},
    }
    return {
        key: sorted(items, key=lambda item: (not item, item.casefold()))
        for key, items in values.items()
    }


def write_csv(
    p_releases: list[Release], p_fields: list[CollectionField] | None = None
) -> str:
    custom_fields = sortable_custom_fields(p_fields or [])
    output = io.StringIO(newline="")
    csvwriter = csv.writer(output)
    csvwriter.writerow(
        ["folder", "size", "type", "genre", "artist", "title", "speed"]
        + [field.name for field in custom_fields]
    )
    for release in p_releases:
        csvwriter.writerow(
            [
                release.folder,
                release.size,
                release.type,
                release.sort_genre,
                release.artist,
                release.title,
                release.speed,
            ]
            + [release.custom_fields.get(field.id, "") for field in custom_fields]
        )
    return output.getvalue()


def render_index(
    request: Request,
    user: str = "",
    output: str = "",
    collection: Collection | None = None,
    error: str = "",
    status_code: int = 200,
) -> Response:
    releases = collection.releases if collection else []
    fields = get_fields(releases)
    custom_fields = sortable_custom_fields(collection.fields) if collection else []
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "user": user,
            "type": output,
            "collection": collection,
            "releases": releases,
            "releases_folders": fields["folders"],
            "releases_formats": fields["formats"],
            "releases_types": fields["types"],
            "releases_genres": fields["genres"],
            "custom_fields": custom_fields,
            "custom_field_values": [
                f"custom-field-{field.id}" for field in custom_fields
            ],
            "error": error,
            "token_configured": bool(os.environ.get("DISCOGS_TOKEN")),
        },
        status_code=status_code,
    )


@app.middleware("http")
async def private_response_headers(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@app.get("/", include_in_schema=False)
async def get_html(request: Request) -> Response:
    return render_index(request)


async def read_form(request: Request) -> dict[str, str]:
    content_type = request.headers.get("Content-Type", "").split(";", 1)[0]
    if content_type != "application/x-www-form-urlencoded":
        raise HTTPException(status_code=415, detail="Unsupported form encoding.")
    body = await request.body()
    if len(body) > 4096:
        raise HTTPException(status_code=413, detail="Form submission is too large.")
    try:
        values = parse_qs(
            body.decode("utf-8"), keep_blank_values=True, max_num_fields=3
        )
    except (UnicodeDecodeError, ValueError) as error:
        raise HTTPException(
            status_code=400, detail="Invalid form submission."
        ) from error
    return {key: items[-1] for key, items in values.items() if items}


@app.post("/", include_in_schema=False)
async def post_html(request: Request) -> Response:
    form = await read_form(request)
    user = form.get("user", "").strip()
    output = form.get("type", "")
    token = form.get("user_token", "").strip()

    if not user:
        return render_index(
            request,
            output=output,
            error="Enter your Discogs username.",
            status_code=400,
        )
    if output == "Discogs":
        return RedirectResponse(
            f"https://www.discogs.com/user/{quote(user, safe='')}/collection",
            status_code=303,
        )
    if output not in {"HTML", "CSV"}:
        return render_index(
            request, user=user, error="Choose HTML or CSV output.", status_code=400
        )

    token = token or os.environ.get("DISCOGS_TOKEN", "")
    if not token:
        return render_index(
            request,
            user=user,
            output=output,
            error="Enter your Discogs personal access token.",
            status_code=400,
        )

    try:
        collection = await asyncio.to_thread(fetch_collection, user, token)
    except DiscogsError as error:
        status_code = (
            error.status_code
            if error.status_code in {401, 403, 404, 429}
            else 502
        )
        return render_index(
            request,
            user=user,
            output=output,
            error=str(error),
            status_code=status_code,
        )

    if output == "CSV":
        return Response(
            content=write_csv(collection.releases, collection.fields),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="releases.csv"'},
        )
    return render_index(request, user=user, output=output, collection=collection)
