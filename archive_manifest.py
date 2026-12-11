import argparse
from html.parser import HTMLParser
import json
import math
from pathlib import Path
import re
import sys
from urllib.parse import unquote, urlencode, urljoin, urlsplit
from urllib.request import Request, urlopen

from manifest_files import loop_manifest, write_json


ARCHIVE = "https://archive.org"
IDENTIFIER = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")


def parse_identifier(value):
    parts = urlsplit(value)
    if parts.scheme in ("https", "http") and parts.hostname in ("archive.org", "www.archive.org"):
        segments = parts.path.strip("/").split("/")
        if len(segments) == 2 and segments[0] in ("details", "embed"):
            value = unquote(segments[1])
    if not IDENTIFIER.fullmatch(value):
        raise argparse.ArgumentTypeError("expected an Archive.org identifier, details URL, or embed URL")
    return value


def fetch(path):
    request = Request(ARCHIVE + path, headers={"User-Agent": "archive-manifest-generator/1.0"})
    try:
        with urlopen(request, timeout=30) as response:
            return response.read().decode("utf-8")
    except OSError as error:
        raise ValueError(f"could not fetch {path}: {error}") from error


def fetch_json(path):
    data = json.loads(fetch(path))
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


def collection_items(identifier):
    parameters = {
        "q": f"collection:{identifier} AND mediatype:movies",
        "fields": "identifier",
        "sorts": "identifier asc",
    }
    while True:
        result = fetch_json("/services/search/v1/scrape?" + urlencode(parameters))
        for item in result["items"]:
            yield item["identifier"]
        cursor = result.get("cursor")
        if not cursor:
            return
        if cursor == parameters.get("cursor"):
            raise ValueError(f"search returned the same cursor for {identifier} twice")
        parameters["cursor"] = cursor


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


def playlist_entries(identifier, metadata, warn=warn_to_stderr):
    player = ArchivePlayer()
    player.feed(fetch(f"/embed/{identifier}"))
    if not player.playlist:
        warn(f"{identifier} has no embedded playlist.")
        return

    files = {file["name"]: file for file in metadata.get("files", [])}
    prefix = f"/download/{identifier}/"
    for entry in player.playlist:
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


def read_entries(identifier, metadata, warn):
    media_type = metadata.get("metadata", {}).get("mediatype")
    if media_type == "movies":
        yield from playlist_entries(identifier, metadata, warn)
    elif media_type == "collection":
        for item in collection_items(identifier):
            yield from playlist_entries(item, fetch_json(f"/metadata/{item}"), warn)
    else:
        raise ValueError(f"{identifier} is not a video item or collection")


def read_archive(identifier, warn=warn_to_stderr):
    metadata = fetch_json(f"/metadata/{identifier}")
    content = list(read_entries(identifier, metadata, warn))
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
