import math
import re
from urllib.parse import parse_qs, urlsplit


YOUTUBE_PLAYLIST = "youtube-playlist"
LOOP = "loop"
YOUTUBE = "https://www.youtube.com"
YOUTUBE_ID = re.compile(r"[A-Za-z0-9_-]+")


def playlist_id(value):
    url = urlsplit(value)
    host = url.hostname or ""
    identifier = parse_qs(url.query).get("list", [""])[0]
    is_youtube = host in ("youtu.be", "youtube.com") or host.endswith(".youtube.com")
    if url.scheme not in ("https", "http") or not is_youtube or not YOUTUBE_ID.fullmatch(identifier):
        raise ValueError("Enter a YouTube playlist or video URL that contains a playlist ID.")
    return identifier


def read_youtube(downloader, identifier, warn, operation):
    response = downloader.playlist(f"{YOUTUBE}/playlist?list={identifier}", operation)
    entries = response.get("entries") if isinstance(response, dict) else None
    if not isinstance(entries, list) or not entries:
        raise ValueError("yt-dlp returned no videos for this playlist.")

    videos = []
    for entry in entries:
        operation.check()
        if entry is None:
            warn("Skipped an unavailable video.")
            continue
        video_id = entry.get("id")
        if not isinstance(video_id, str) or not YOUTUBE_ID.fullmatch(video_id):
            raise ValueError("yt-dlp returned an invalid or missing video ID.")
        duration = entry.get("duration")
        if duration is None:
            warn(f"Skipped {entry.get('title') or video_id} because its duration is unavailable.")
            continue
        if type(duration) not in (int, float) or not math.isfinite(duration) or duration < 0:
            raise ValueError(f"Video {video_id} has an invalid duration.")
        videos.append({"id": video_id, "duration": duration})

    if not videos:
        raise ValueError("No playlist videos had an available duration.")
    title = response.get("title")
    return title if isinstance(title, str) and title.strip() else identifier, videos


def youtube_loop(videos):
    return [
        {"engine": "video", "props": f"{YOUTUBE}/watch?v={video['id']}", "duration": video["duration"]}
        for video in videos
    ]
