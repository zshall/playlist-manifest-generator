import argparse
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from http.client import HTTPException, IncompleteRead
from itertools import islice
import json
import math
from pathlib import Path
import re
import ssl
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlencode, urljoin, urlsplit
from urllib.request import Request, urlopen

from https_context import create_https_context
from manifest_files import loop_manifest, write_json
from operation import Operation


ARCHIVE = "https://archive.org"
IDENTIFIER = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
COLLECTION_WORKERS = 3


class ArchiveRequestError(ValueError):
    def __init__(self, path, reason, status=None):
        super().__init__(f"could not fetch {path}: {reason}")
        self.status = status


def parse_identifier(value):
    parts = urlsplit(value)
    if parts.scheme in ("https", "http") and parts.hostname in ("archive.org", "www.archive.org"):
        segments = parts.path.strip("/").split("/")
        if len(segments) == 2 and segments[0] in ("details", "embed"):
            value = unquote(segments[1])
    if not IDENTIFIER.fullmatch(value):
        raise argparse.ArgumentTypeError("expected an Archive.org identifier, details URL, or embed URL")
    return value


def retry_after(error, fallback):
    value = error.headers.get("Retry-After") if error.headers else None
    if not value:
        return fallback
    if value.isascii() and value.isdecimal():
        return int(value)
    try:
        target = parsedate_to_datetime(value)
        return max(0, (target - datetime.now(timezone.utc)).total_seconds())
    except (TypeError, ValueError, OverflowError):
        return fallback


def fetch(path, operation):
    request = Request(ARCHIVE + path, headers={"User-Agent": "archive-manifest-generator/1.0"})
    context = create_https_context()
    for attempt in range(3):
        operation.check()
        operation.log(f"GET {path}", detail=True)
        operation.check()
        delay = 2 ** attempt
        try:
            with urlopen(request, timeout=15, context=context) as response:
                data = bytearray()
                while chunk := response.read1(64 * 1024):
                    operation.check()
                    data.extend(chunk)
                operation.check()
                if response.length:
                    raise IncompleteRead(bytes(data), response.length)
                return data.decode("utf-8")
        except HTTPError as error:
            error.close()
            operation.check()
            delay = retry_after(error, delay)
            if attempt == 2 or error.code not in (429, 500, 502, 503, 504) or delay > 30:
                raise ArchiveRequestError(path, error, error.code) from error
            reason = str(error)
        except (OSError, HTTPException) as error:
            operation.check()
            reason = error.reason if isinstance(error, URLError) else error
            if isinstance(reason, ssl.SSLCertVerificationError):
                raise ArchiveRequestError(
                    path, f"could not verify Archive.org's HTTPS certificate ({reason.verify_message})"
                ) from error
            if attempt == 2:
                raise ArchiveRequestError(path, error) from error
            reason = str(error)
        operation.log(f"Archive.org request failed. Retrying in {delay:g} seconds…")
        operation.log(f"{path}: {reason}", detail=True)
        operation.wait(delay)


def fetch_json(path, operation):
    data = json.loads(fetch(path, operation))
    if data == [] and path.startswith("/metadata/"):
        raise ArchiveRequestError(path, "item metadata is unavailable", 404)
    if not isinstance(data, dict) or data.get("error"):
        message = data.get("error") if isinstance(data, dict) else "unexpected response"
        raise ValueError(f"{path}: {message}")
    return data


class ArchivePlayer(HTMLParser):
    playlist = None

    def handle_starttag(self, tag, attrs):
        if tag == "play-av" and self.playlist is None:
            playlist = dict(attrs).get("playlist")
            if playlist is not None:
                self.playlist = json.loads(playlist)


def collection_items(identifier, operation):
    parameters = {
        "q": f"collection:{identifier} AND mediatype:movies",
        "fields": "identifier",
        "sorts": "identifier asc",
    }
    cursors = set()
    page = 1
    while True:
        operation.log(f"Reading Archive.org collection index (page {page})…")
        result = fetch_json("/services/search/v1/scrape?" + urlencode(parameters), operation)
        for item in result["items"]:
            yield item["identifier"]
        cursor = result.get("cursor")
        if not cursor:
            return
        if cursor in cursors:
            raise ValueError(f"search returned the same cursor for {identifier} twice")
        cursors.add(cursor)
        parameters["cursor"] = cursor
        page += 1


def duration_seconds(value):
    if isinstance(value, bool) or value is None:
        return None
    text = str(value).strip()
    clock = re.fullmatch(r"(?:(\d+):)?(\d+):([0-5]\d(?:\.\d+)?)", text)
    try:
        if clock:
            hours, minutes, seconds = clock.groups()
            value = 3600 * int(hours or 0) + 60 * int(minutes) + float(seconds)
        else:
            value = float(text)
    except (ValueError, OverflowError):
        return None
    return value if math.isfinite(value) and value > 0 else None


def mp4_sources(entry):
    sources = []
    for source in entry.get("sources", []):
        if not source.get("file"):
            continue
        url = urljoin(ARCHIVE, source["file"])
        parts = urlsplit(url)
        if parts.scheme not in ("https", "http") or not parts.hostname:
            continue
        kind = source.get("type")
        if kind in ("mp4", "video/mp4") or (not kind and parts.path.lower().endswith(".mp4")):
            height = str(source.get("height", ""))
            sources.append((int(height) if height.isdecimal() else 0, url))
    # Keep the player's source order when multiple MP4s have the same height.
    sources.sort(key=lambda source: source[0], reverse=True)
    return (url for _, url in sources)


def warn_to_stderr(message):
    print(f"Warning: {message}", file=sys.stderr)


def playlist_entries(identifier, metadata, warn, operation):
    player = ArchivePlayer()
    player.feed(fetch(f"/embed/{identifier}", operation))
    if not player.playlist:
        warn(f"{identifier} has no embedded playlist.")
        return

    files = {file["name"]: file for file in metadata.get("files", [])}
    prefix = f"/download/{identifier}/"
    for entry in player.playlist:
        operation.check()
        for url in mp4_sources(entry):
            path = unquote(urlsplit(url).path)
            file = files.get(path[len(prefix):], {}) if path.startswith(prefix) else {}
            if file.get("private") in (True, "true", "1"):
                continue
            duration = duration_seconds(file.get("length")) or duration_seconds(entry.get("duration"))
            if duration is not None:
                yield {"engine": "video", "props": url, "duration": duration}
                break
        else:
            title = entry.get("title") or entry.get("orig") or "untitled video"
            warn(f"{identifier}: skipping {title} (no public MP4 with a duration).")


def read_collection(identifier, warn, operation):
    items = list(dict.fromkeys(collection_items(identifier, operation)))
    operation.log(f"Found {len(items)} video items in the Archive.org collection.")
    results = [[] for _ in items]
    pending = iter(enumerate(items))
    completed = video_count = 0

    def read_item(item):
        warnings = []
        operation.log(f"Reading item {item}", detail=True)
        try:
            metadata = fetch_json(f"/metadata/{item}", operation)
            videos = list(playlist_entries(item, metadata, warnings.append, operation))
        except ArchiveRequestError as error:
            if error.status not in (401, 403, 404, 410):
                raise
            warnings.append(f"{item}: skipping unavailable item ({error}).")
            videos = []
        return videos, warnings

    with ThreadPoolExecutor(max_workers=COLLECTION_WORKERS) as workers:
        active = {workers.submit(read_item, item): index
                  for index, item in islice(pending, COLLECTION_WORKERS)}
        while active:
            operation.check()
            done, _ = wait(active, timeout=0.2, return_when=FIRST_COMPLETED)
            for future in done:
                operation.check()
                index = active.pop(future)
                videos, warnings = future.result()
                results[index] = videos
                for warning in warnings:
                    warn(warning)
                completed += 1
                video_count += len(videos)
                operation.log(f"{items[index]}: found {len(videos)} playable video(s).", detail=True)
                operation.log(f"Archive.org items {completed:,}/{len(items):,} checked · {video_count:,} videos found")
                for next_index, item in islice(pending, 1):
                    active[workers.submit(read_item, item)] = next_index
    return [video for item in results for video in item]


def read_archive(identifier, warn=warn_to_stderr, operation=None):
    operation = operation or Operation()
    operation.log(f"Reading Archive.org metadata for {identifier}…")
    metadata = fetch_json(f"/metadata/{identifier}", operation)
    media_type = metadata.get("metadata", {}).get("mediatype")
    if media_type == "movies":
        operation.log(f"Reading the Archive.org player playlist for {identifier}…")
        content = list(playlist_entries(identifier, metadata, warn, operation))
    elif media_type == "collection":
        content = read_collection(identifier, warn, operation)
    else:
        raise ValueError(f"{identifier} is not a video item or collection")
    if not content:
        raise ValueError("no playable MP4s with durations found")
    title = metadata["metadata"].get("title")
    if isinstance(title, list):
        title = next((value for value in title if isinstance(value, str) and value.strip()), None)
    return title if isinstance(title, str) and title.strip() else identifier, content


def main():
    parser = argparse.ArgumentParser(
        description="Generate a loop manifest from an Archive.org video item or collection."
    )
    parser.add_argument("source", type=parse_identifier, help="Archive.org identifier or URL")
    parser.add_argument("-o", "--output", type=Path, help="output path (default: <identifier>.json)")
    args = parser.parse_args()
    output = args.output or Path(args.source + ".json")
    try:
        _, content = read_archive(args.source)
        write_json(output, loop_manifest(content))
    except (OSError, ValueError) as error:
        parser.exit(1, f"Error: {error}\n")
    print(f"Wrote {len(content)} video(s) to {output}")


if __name__ == "__main__":
    main()
