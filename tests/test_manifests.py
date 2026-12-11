import hashlib
import html
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from archive_manifest import parse_identifier, read_archive
from manifest_files import loop_manifest, write_json
from youtube_manifest import playlist_id, read_youtube, youtube_loop
from ytdlp import EXECUTABLE, RELEASE_API, YtDlp


class ManifestTests(unittest.TestCase):
    def test_youtube_watch_url_and_both_manifest_formats(self):
        playlist = playlist_id("https://www.youtube.com/watch?v=first&list=PL-example")
        downloader = Mock()
        downloader.playlist.return_value = {
            "title": "Example playlist",
            "entries": [{"id": "first", "duration": 12.5}, {"id": "missing", "duration": None}],
        }
        warnings = []
        title, videos = read_youtube(downloader, playlist, warnings.append, Mock())
        self.assertEqual(downloader.playlist.call_args.args[0],
                         "https://www.youtube.com/playlist?list=PL-example")
        self.assertEqual(title, "Example playlist")
        self.assertEqual(videos, [{"id": "first", "duration": 12.5}])
        self.assertIn("missing", warnings[0])
        self.assertEqual(loop_manifest(youtube_loop(videos)), {
            "version": 1,
            "content": [{"engine": "video", "props": "https://www.youtube.com/watch?v=first",
                         "duration": 12.5}],
        })

    def test_archive_collection_keeps_player_order_and_skips_private_sources(self):
        identifier = parse_identifier("https://archive.org/details/example/")
        collection = {"metadata": {"title": ["Example collection"], "mediatype": "collection"}}
        item = {"files": [{"name": "private.mp4", "private": "true"},
                          {"name": "first clip.mp4", "length": "00:01:24.5"}]}
        entries = [
            {"sources": [
                {"file": "/download/item/first%20clip.mp4", "height": 720},
                {"file": "/download/item/private.mp4", "height": 1080},
            ]},
            {"sources": [{"file": "/download/item/second.mp4"}], "duration": "42"},
            {"title": "Missing", "sources": [{"file": "/download/item/unknown.mp4"}]},
        ]
        markup = f'<play-av playlist="{html.escape(json.dumps(entries), quote=True)}"></play-av>'
        with patch("archive_manifest.fetch_json", side_effect=[
            collection, {"items": [{"identifier": "item"}], "cursor": "second+page"}, item, {"items": []},
        ]) as fetch_json, patch("archive_manifest.fetch", return_value=markup):
            warnings = []
            title, content = read_archive(identifier, warnings.append)
        self.assertIn("cursor=second%2Bpage", fetch_json.call_args.args[0])
        self.assertEqual(title, "Example collection")
        self.assertEqual([entry["duration"] for entry in content], [84.5, 42])
        self.assertTrue(content[0]["props"].endswith("/first%20clip.mp4"))
        self.assertIn("Missing", warnings[0])

    def test_failed_json_write_leaves_existing_manifest_intact(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "playlist.json"
            write_json(path, [{"id": "first", "duration": 12.5}])
            original = path.read_bytes()
            with self.assertRaises(ValueError):
                write_json(path, [float("nan")])
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(list(Path(folder).iterdir()), [path])


class UpdateTests(unittest.TestCase):
    def test_install_update_and_failed_download(self):
        original = b"original executable"
        replacement = b"replacement executable"
        progress = Mock()

        def release_response(version, expected):
            digest = hashlib.sha256(expected).hexdigest()
            return io.BytesIO(json.dumps({"tag_name": version, "assets": [
                {"name": EXECUTABLE, "digest": f"sha256:{digest}"},
            ]}).encode())

        with TemporaryDirectory() as folder:
            downloader = YtDlp(Path(folder))
            with patch("ytdlp.open_release_url", side_effect=[
                release_response("2026.12.01", original), io.BytesIO(original),
                release_response("2026.12.01", original),
            ]) as download:
                downloader.update(progress)
                self.assertEqual(downloader.find().read_bytes(), original)
                self.assertIn("up to date", downloader.update(progress))
                self.assertEqual(download.call_args.args[0], RELEASE_API)
            with patch("ytdlp.open_release_url", side_effect=[
                release_response("2026.12.02", replacement), io.BytesIO(b"incomplete"),
            ]), self.assertRaisesRegex(ValueError, "SHA-256"):
                downloader.update(progress)
            self.assertEqual(downloader.managed.read_bytes(), original)
            self.assertEqual(list(Path(folder).iterdir()), [downloader.managed])
            with patch("ytdlp.open_release_url", side_effect=[
                release_response("2026.12.02", replacement), io.BytesIO(replacement),
            ]):
                downloader.update(progress)
            self.assertEqual(downloader.managed.read_bytes(), replacement)


if __name__ == "__main__":
    unittest.main()
