import hashlib
import html
from http.client import HTTPResponse
import io
import json
from pathlib import Path
import ssl
import sys
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

from archive_manifest import ArchiveRequestError, fetch, parse_identifier, read_archive, read_collection
from manifest_files import loop_manifest, write_json
from operation import Operation, OperationStopped
from youtube_manifest import playlist_id, read_youtube, youtube_loop
from ytdlp import EXECUTABLE, RELEASE_API, YtDlp, open_release_url


class ManifestTests(unittest.TestCase):
    def test_youtube_watch_url_and_both_manifest_formats(self):
        playlist = playlist_id("https://www.youtube.com/watch?v=first&list=PL-example")
        downloader = Mock()
        downloader.playlist.return_value = {
            "title": "Example playlist",
            "entries": [{"id": "first", "duration": 12.5}, {"id": "missing", "duration": None}],
        }
        warnings = []
        title, videos = read_youtube(downloader, playlist, warnings.append, Operation())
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
            collection, {"items": [{"identifier": "item"}], "cursor": "second+page"}, {"items": []}, item,
        ]) as fetch_json, patch("archive_manifest.fetch", return_value=markup):
            warnings = []
            title, content = read_archive(identifier, warnings.append)
        self.assertIn("cursor=second%2Bpage", fetch_json.call_args_list[2].args[0])
        self.assertEqual(title, "Example collection")
        self.assertEqual([entry["duration"] for entry in content], [84.5, 42])
        self.assertTrue(content[0]["props"].endswith("/first%20clip.mp4"))
        self.assertIn("Missing", warnings[0])

    def test_collection_keeps_identifier_order_when_workers_finish_out_of_order(self):
        second_finished = Event()
        logs = []

        def report(message, detail):
            logs.append(message)
            if message.startswith("second: found"):
                second_finished.set()

        def fetch_item(path, operation):
            if path.endswith("/gone"):
                raise ArchiveRequestError(path, "HTTP Error 404", 404)
            return {}

        def playlist(identifier, metadata, warn, operation):
            if identifier == "first":
                self.assertTrue(second_finished.wait(3))
            return [{"props": identifier}]

        warnings = []
        with patch("archive_manifest.collection_items", return_value=["first", "gone", "second"]), \
                patch("archive_manifest.fetch_json", side_effect=fetch_item), \
                patch("archive_manifest.playlist_entries", side_effect=playlist):
            content = read_collection("collection", warnings.append, Operation(report))
        self.assertEqual([video["props"] for video in content], ["first", "second"])
        self.assertIn("gone: skipping unavailable item", warnings[0])
        self.assertIn("Archive.org items 3/3 checked · 2 videos found", logs)

    def test_stop_interrupts_archive_retry_wait(self):
        def report(message, detail):
            if "Retrying" in message:
                operation.stop()

        operation = Operation(report)
        error = HTTPError("https://archive.org/metadata/example", 429, "Too Many Requests",
                          {"Retry-After": "20"}, io.BytesIO())
        with patch("archive_manifest.urlopen", side_effect=error) as request:
            with self.assertRaises(OperationStopped):
                fetch("/metadata/example", operation)
        request.assert_called_once()

    def test_archive_retries_truncated_http_body(self):
        def response(body):
            socket = Mock()
            socket.makefile.return_value = io.BytesIO(b"HTTP/1.1 200 OK\r\nContent-Length: 4\r\n\r\n" + body)
            reply = HTTPResponse(socket)
            reply.begin()
            return reply

        operation = Operation()
        with patch("archive_manifest.urlopen", side_effect=[response(b"ab"), response(b"abcd")]) as request, \
                patch.object(operation, "wait") as retry_wait:
            self.assertEqual(fetch("/metadata/example", operation), "abcd")
        self.assertEqual(request.call_count, 2)
        retry_wait.assert_called_once_with(1)

    def test_archive_request_loads_bundled_roots_on_an_empty_trust_store(self):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.assertEqual(context.get_ca_certs(), [])
        response = Mock(length=0)
        response.read1.side_effect = [b"{}", b""]

        with patch("https_context.ssl.create_default_context", return_value=context), \
                patch("archive_manifest.urlopen") as request:
            request.return_value.__enter__.return_value = response
            self.assertEqual(fetch("/metadata/example", Operation()), "{}")

        self.assertIs(request.call_args.kwargs["context"], context)
        self.assertTrue(context.get_ca_certs())
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)

    def test_archive_request_reports_untrusted_certificates_without_retrying(self):
        problem = ssl.SSLCertVerificationError(1, "certificate verify failed")
        problem.verify_message = "self-signed certificate in certificate chain"
        operation = Operation()
        with patch("archive_manifest.urlopen", side_effect=URLError(problem)) as request, \
                patch.object(operation, "wait") as retry_wait:
            with self.assertRaisesRegex(ArchiveRequestError, problem.verify_message):
                fetch("/metadata/example", operation)
        request.assert_called_once()
        retry_wait.assert_not_called()

    def test_failed_json_write_leaves_existing_manifest_intact(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "playlist.json"
            write_json(path, [{"id": "first", "duration": 12.5}])
            original = path.read_bytes()
            with self.assertRaises(ValueError):
                write_json(path, [float("nan")])
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(list(Path(folder).iterdir()), [path])

    def test_stop_before_commit_leaves_existing_manifest_intact(self):
        operation = Operation()
        operation.stop()
        with TemporaryDirectory() as folder:
            path = Path(folder) / "playlist.json"
            write_json(path, [{"id": "original"}])
            with self.assertRaises(OperationStopped):
                write_json(path, [{"id": "new"}], before_replace=operation.begin_commit)
            self.assertEqual(json.loads(path.read_bytes()), [{"id": "original"}])
            self.assertEqual(list(Path(folder).iterdir()), [path])

    def test_stop_ends_running_yt_dlp_process(self):
        def report(message, detail):
            if message == "started":
                operation.stop()

        operation = Operation(report)
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            downloader = YtDlp(directory)
            command = [sys.executable, "-u", "-c", "import sys, time; print('started', file=sys.stderr); time.sleep(60)"]
            with (directory / "stdout").open("wb") as output, downloader.start_process(command, output) as process:
                with self.assertRaises(OperationStopped):
                    downloader.wait_for_playlist(process, operation)
                self.assertIsNotNone(process.poll())


class UpdateTests(unittest.TestCase):
    def test_release_request_loads_bundled_roots_on_an_empty_trust_store(self):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.assertEqual(context.get_ca_certs(), [])

        with patch("https_context.ssl.create_default_context", return_value=context), patch("ytdlp.urlopen") as request:
            open_release_url(RELEASE_API)

        self.assertIs(request.call_args.kwargs["context"], context)
        self.assertTrue(context.get_ca_certs())
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)

    def test_release_request_reports_untrusted_certificates(self):
        problem = ssl.SSLCertVerificationError(1, "certificate verify failed")
        problem.verify_message = "unable to get local issuer certificate"
        with patch("ytdlp.urlopen", side_effect=URLError(problem)) as request:
            with self.assertRaisesRegex(ValueError, "Could not verify GitHub's HTTPS certificate"):
                open_release_url(RELEASE_API)
        request.assert_called_once()

    def test_install_update_and_failed_download(self):
        original = b"original executable"
        replacement = b"replacement executable"
        operation = Operation()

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
                downloader.update(operation)
                self.assertEqual(downloader.find().read_bytes(), original)
                self.assertIn("up to date", downloader.update(operation))
                self.assertEqual(download.call_args.args[0], RELEASE_API)
            with patch("ytdlp.open_release_url", side_effect=[
                release_response("2026.12.02", replacement), io.BytesIO(b"incomplete"),
            ]), self.assertRaisesRegex(ValueError, "SHA-256"):
                downloader.update(operation)
            self.assertEqual(downloader.managed.read_bytes(), original)
            self.assertEqual(list(Path(folder).iterdir()), [downloader.managed])
            with patch("ytdlp.open_release_url", side_effect=[
                release_response("2026.12.02", replacement), io.BytesIO(replacement),
            ]):
                downloader.update(operation)
            self.assertEqual(downloader.managed.read_bytes(), replacement)


if __name__ == "__main__":
    unittest.main()
