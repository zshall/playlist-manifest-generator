import ctypes
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import Request, urlopen


RELEASE_API = "https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest"
RELEASE_DOWNLOADS = "https://github.com/yt-dlp/yt-dlp/releases/download"
EXECUTABLE = "yt-dlp.exe"


def open_release_url(url):
    request = Request(url, headers={"User-Agent": "Playlist-Manifest-Generator"})
    return urlopen(request, timeout=30)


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

    def update(self, progress):
        progress("Checking GitHub for the latest yt-dlp release…")
        with open_release_url(RELEASE_API) as response:
            release = json.load(response)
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

        progress(f"Downloading yt-dlp {version}…")
        self.managed.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = None
        checksum = hashlib.sha256()
        url = f"{RELEASE_DOWNLOADS}/{version}/{EXECUTABLE}"
        try:
            with NamedTemporaryFile(dir=self.managed.parent, suffix=".tmp", delete=False) as file:
                temporary_path = Path(file.name)
                with open_release_url(url) as response:
                    while chunk := response.read(1024 * 1024):
                        file.write(chunk)
                        checksum.update(chunk)
            if checksum.hexdigest() != expected_hash:
                raise ValueError("The yt-dlp download failed its SHA-256 check.")
            temporary_path.replace(self.managed)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
        return f"yt-dlp {version} is ready."

    def playlist(self, url, progress):
        executable = self.find()
        if executable is None:
            self.update(progress)
            executable = self.managed
        progress("Reading the YouTube playlist…")
        command = [
            str(executable), "--ignore-config", "--no-plugin-dirs", "--yes-playlist",
            "--flat-playlist", "--dump-single-json", "--simulate", "--encoding", "utf-8",
            "--socket-timeout", "20", "--", url,
        ]
        # A frozen app's DLL directory would otherwise be inherited by yt-dlp.
        bundle_dir = getattr(sys, "_MEIPASS", None)
        if bundle_dir and os.name == "nt":
            ctypes.windll.kernel32.SetDllDirectoryW(None)
        try:
            result = subprocess.run(
                command, stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8",
                errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                timeout=180,
            )
        except subprocess.TimeoutExpired as error:
            raise ValueError("yt-dlp timed out while reading the playlist.") from error
        finally:
            if bundle_dir and os.name == "nt":
                ctypes.windll.kernel32.SetDllDirectoryW(ctypes.c_wchar_p(bundle_dir))
        if result.returncode:
            details = [line for line in result.stderr.splitlines() if line.strip()]
            message = details[-1][:600] if details else f"exit code {result.returncode}"
            raise ValueError(f"yt-dlp could not read the playlist.\n\n{message}")
        return json.loads(result.stdout)
