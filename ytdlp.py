from collections import deque
import ctypes
import hashlib
import json
import os
import re
import ssl
import subprocess
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryFile
from threading import Thread
from time import monotonic
from urllib.error import URLError
from urllib.request import Request, urlopen

import certifi


RELEASE_API = "https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest"
RELEASE_DOWNLOADS = "https://github.com/yt-dlp/yt-dlp/releases/download"
EXECUTABLE = "yt-dlp.exe"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def open_release_url(url):
    request = Request(url, headers={"User-Agent": "Playlist-Manifest-Generator"})
    context = ssl.create_default_context()
    # A new Windows installation may not have cached the issuer chain yet.
    context.load_verify_locations(cafile=certifi.where())
    try:
        return urlopen(request, timeout=30, context=context)
    except URLError as error:
        if isinstance(error.reason, ssl.SSLCertVerificationError):
            raise ValueError(
                f"Could not verify GitHub's HTTPS certificate.\n\n{error.reason.verify_message}"
            ) from error
        raise


def stop_process(process):
    if process.poll() is not None:
        return
    if os.name == "nt":
        taskkill = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "taskkill.exe"
        try:
            # The standalone yt-dlp executable can launch a child process.
            subprocess.run([str(taskkill), "/PID", str(process.pid), "/T", "/F"],
                           capture_output=True, timeout=5, creationflags=NO_WINDOW)
        except (OSError, subprocess.TimeoutExpired):
            pass
    if process.poll() is None:
        process.kill()
        process.wait()


class YtDlp:
    def __init__(self, app_data):
        self.managed = app_data / EXECUTABLE

    def find(self):
        app = Path(sys.executable if getattr(sys, "frozen", False) else __file__)
        for candidate in (self.managed, app.with_name(EXECUTABLE)):
            if candidate.is_file():
                return candidate
        for entry in os.get_exec_path():
            directory = Path(entry.strip('"'))
            if directory.is_absolute() and (directory / EXECUTABLE).is_file():
                return directory / EXECUTABLE
        return None

    def update(self, operation):
        operation.check()
        operation.log("Checking GitHub for the latest yt-dlp release…")
        with open_release_url(RELEASE_API) as response:
            release = json.load(response)
        operation.check()
        version = release.get("tag_name", "")
        asset = next((item for item in release["assets"] if item["name"] == EXECUTABLE), {})
        digest = asset.get("digest") or ""
        if not re.fullmatch(r"\d{4}\.\d{2}\.\d{2}(?:\.\d+)?", version):
            raise ValueError("GitHub returned an unrecognized yt-dlp release version.")
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
            raise ValueError("GitHub did not provide a SHA-256 digest for yt-dlp.exe.")
        expected_hash = digest.removeprefix("sha256:")
        if self.managed.is_file():
            with self.managed.open("rb") as installed:
                if hashlib.file_digest(installed, "sha256").hexdigest() == expected_hash:
                    return f"yt-dlp {version} is up to date."

        operation.log(f"Downloading yt-dlp {version}…")
        self.managed.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = None
        checksum = hashlib.sha256()
        url = f"{RELEASE_DOWNLOADS}/{version}/{EXECUTABLE}"
        try:
            with NamedTemporaryFile(dir=self.managed.parent, suffix=".tmp", delete=False) as file:
                temporary_path = Path(file.name)
                with open_release_url(url) as response:
                    while chunk := response.read1(64 * 1024):
                        operation.check()
                        file.write(chunk)
                        checksum.update(chunk)
            operation.check()
            operation.log("Verifying the yt-dlp download checksum…", detail=True)
            if checksum.hexdigest() != expected_hash:
                raise ValueError("The yt-dlp download failed its SHA-256 check.")
            temporary_path.replace(self.managed)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
        return f"yt-dlp {version} is ready."

    def playlist(self, url, operation):
        operation.check()
        executable = self.find()
        if executable is None:
            operation.log(self.update(operation), detail=True)
            executable = self.managed
        operation.check()
        operation.log("Reading the YouTube playlist…")
        operation.log(f"Using {executable}", detail=True)
        command = [
            str(executable), "--ignore-config", "--no-plugin-dirs", "--yes-playlist",
            "--flat-playlist", "--dump-single-json", "--simulate", "--encoding", "utf-8",
            "--verbose", "--color", "never", "--socket-timeout", "20", "--", url,
        ]
        with TemporaryFile() as output:
            process = self.start_process(command, output)
            with process:
                self.wait_for_playlist(process, operation)
            output.seek(0)
            return json.load(output)

    def start_process(self, command, output):
        # A frozen app's DLL directory would otherwise be inherited by yt-dlp.
        bundle_dir = getattr(sys, "_MEIPASS", None)
        if bundle_dir and os.name == "nt":
            ctypes.windll.kernel32.SetDllDirectoryW(None)
        try:
            return subprocess.Popen(
                command, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.PIPE,
                encoding="utf-8", errors="replace", creationflags=NO_WINDOW,
            )
        finally:
            if bundle_dir and os.name == "nt":
                ctypes.windll.kernel32.SetDllDirectoryW(ctypes.c_wchar_p(bundle_dir))

    def wait_for_playlist(self, process, operation):
        details = deque(maxlen=30)

        def read_stderr():
            for line in process.stderr:
                message = line.strip()
                if message:
                    details.append(message)
                    operation.log(message, detail=True)

        reader = Thread(target=read_stderr, daemon=True)
        reader.start()
        deadline = monotonic() + 180
        try:
            while process.poll() is None:
                operation.wait(0.1)
                if monotonic() >= deadline:
                    raise ValueError("yt-dlp timed out while reading the playlist.")
            operation.check()
        finally:
            stop_process(process)
            reader.join()
        if process.returncode:
            fallback = details[-1] if details else f"exit code {process.returncode}"
            message = next((line for line in reversed(details) if line.startswith("ERROR:")), fallback)[:600]
            raise ValueError(f"yt-dlp could not read the playlist.\n\n{message}")
