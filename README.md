# Playlist Manifest Generator

## Windows desktop app

Download `PlaylistManifestGenerator.exe` and double-click it on Windows 10 or 11
(x64). The app is a single executable and needs no installer, Python, or FFmpeg.
If you are signed in to GitHub, the `PlaylistManifestGenerator-Windows-x64`
ZIP is available under **Artifacts** on a successful
[Windows build run](https://github.com/zshall/playlist-manifest-generator/actions/workflows/windows-build.yml).
Extract the executable from the ZIP before running it.

- **YouTube** accepts a playlist URL or a watch URL with a playlist ID. The app
  defaults to a loop manifest. Choose **YouTube playlist manifest** in
  **Settings** and save the setting to use the compact format instead.
- **Archive.org** accepts a video item or collection URL, or a bare identifier.
  It creates a loop manifest from public MP4 sources in player order.

Choose an output file and select **Generate manifest**. After a loop manifest is
saved, the TVS channel example uses the source title and output filename.

Large Archive.org collections can take several minutes. The status line shows
how many items have been checked and how many playable videos were found.
Turn on **Verbose output** to see requests, retries, and skipped items.
**Stop** cancels generation without replacing the destination. It can take a
few seconds for active network requests to finish or time out.

YouTube uses `yt-dlp.exe` next to the app or on `PATH` if available. On first use,
the app automatically downloads the official Windows release when it cannot find
an existing copy. **Settings → Update yt-dlp** installs or refreshes an app-managed
copy in `%LOCALAPPDATA%\PlaylistManifestGenerator`, which the app then uses for
YouTube. The executable includes the [Certifi CA bundle](https://github.com/certifi/python-certifi)
to verify GitHub downloads on fresh Windows installations. Archive.org generation
uses the Internet Archive directly.

### Build from source on Windows

Use the 64-bit edition of Python 3.11 or newer with Tkinter installed. Set up
the build environment once from the repository root in PowerShell:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
```

In VS Code, press **Ctrl+Shift+B** to run **Build Windows executable**.

To test and build from PowerShell directly, run:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m PyInstaller --onefile --windowed --name PlaylistManifestGenerator --copy-metadata certifi --workpath build/work --specpath build --distpath dist playlist_manifest_app.py
```

The executable is written to `dist\PlaylistManifestGenerator.exe`.

## Command-line scripts

The Bash script `playlist-generator.sh` and the native Windows PowerShell
script `playlist-generator.ps1` use
[`yt-dlp`](https://github.com/yt-dlp/yt-dlp) to read a YouTube playlist and
create a JSON manifest containing each available video's ID and duration. They
read playlist metadata only; they do not download the videos.

For example, this Bash command:

```text
./playlist-generator.sh 'https://www.youtube.com/watch?v=qeMFqkcPYcg&list=PLpYWKGMgRA1uU9lyMtR8vQBzc4HrjpqYu'
```

creates `PLpYWKGMgRA1uU9lyMtR8vQBzc4HrjpqYu.json` in the current directory:

```json
[
  {"id":"qeMFqkcPYcg","duration":215},
  {"id":"CdqoNKCCt7A","duration":263},
  {"id":"ST86JM1RPl0","duration":191},
  ...
]
```

On Windows, the equivalent PowerShell command is:

```powershell
.\playlist-generator.ps1 'https://www.youtube.com/watch?v=qeMFqkcPYcg&list=PLpYWKGMgRA1uU9lyMtR8vQBzc4HrjpqYu'
```

## Output formats

Both scripts accept an optional `--format` argument. The option may appear
before or after the playlist URL.

### YouTube playlist manifest

`youtube-playlist` is the default, so these two commands are equivalent:

```bash
./playlist-generator.sh 'https://www.youtube.com/playlist?list=YOUR_PLAYLIST_ID'
./playlist-generator.sh --format youtube-playlist 'https://www.youtube.com/playlist?list=YOUR_PLAYLIST_ID'
```

On Windows:

```powershell
.\playlist-generator.ps1 'https://www.youtube.com/playlist?list=YOUR_PLAYLIST_ID'
.\playlist-generator.ps1 --format youtube-playlist 'https://www.youtube.com/playlist?list=YOUR_PLAYLIST_ID'
```

This format produces a JSON array of video IDs and durations, as shown above.

### Loop manifest

Use `--format loop` to create a version 1 loop manifest:

```bash
./playlist-generator.sh --format loop 'https://www.youtube.com/playlist?list=YOUR_PLAYLIST_ID'
```

On Windows:

```powershell
.\playlist-generator.ps1 --format loop 'https://www.youtube.com/playlist?list=YOUR_PLAYLIST_ID'
```

The resulting file has this shape:

```json
{
  "version": 1,
  "content": [
    {
      "engine": "video",
      "props": "https://www.youtube.com/watch?v=qeMFqkcPYcg",
      "duration": 215
    },
    {
      "engine": "video",
      "props": "https://www.youtube.com/watch?v=CdqoNKCCt7A",
      "duration": 263
    }
  ]
}
```

The YouTube generators use `version` 1, the `video` engine, and a full YouTube
watch URL in `props`.

## Archive.org loop manifest

Use the Archive.org script with an item or collection URL, or with its bare
identifier. It requires Python 3.8 or newer and uses the standard library.

```bash
python3 archive-manifest-generator.py 'https://archive.org/details/uanvideo'
python3 archive-manifest-generator.py --output home-movies-loop.json lavellefamily
```

On Windows, use `py -3` in place of `python3`. Without `-o` or `--output`, the
script writes `<identifier>.json` in the current directory.

The script follows the embedded player's playlist order. For each entry it
prefers the public MP4 with the highest listed resolution. It reads the
duration in seconds from the selected file's metadata when available and
falls back to the playlist duration. Entries without a public MP4 with a
known duration are skipped with a warning.

For a collection, the script processes video items in identifier order. It
reads metadata and player HTML and writes the version 1 loop format with
direct MP4 URLs in `props`. An existing output file is replaced only after
a non-empty manifest has been generated.

## Output filename

By default, the output file is named after the playlist ID. Use `-o` or its
long form, `--output`, to choose a different filename or path. This follows the
common command-line convention also used by `yt-dlp`.

On macOS or Linux:

```bash
./playlist-generator.sh -o custom-name.json 'https://www.youtube.com/playlist?list=YOUR_PLAYLIST_ID'
./playlist-generator.sh --format loop --output manifests/tv-loop.json 'https://www.youtube.com/playlist?list=YOUR_PLAYLIST_ID'
```

On Windows:

```powershell
.\playlist-generator.ps1 -o custom-name.json 'https://www.youtube.com/playlist?list=YOUR_PLAYLIST_ID'
.\playlist-generator.ps1 --format loop --output manifests\tv-loop.json 'https://www.youtube.com/playlist?list=YOUR_PLAYLIST_ID'
```

The supplied path is used exactly as written; the scripts do not add a `.json`
extension. The destination directory must already exist. Options may appear
before or after the playlist URL.

## Requirements

- `yt-dlp` available on your `PATH`
- Bash on macOS or Linux
- Windows PowerShell 5.1 or PowerShell 7 on Windows

The YouTube scripts do not require `jq`, Python, or FFmpeg. If you install `yt-dlp`
with Python, then Python is required by that installation of `yt-dlp`, but not
by the generator scripts themselves.

See the official
[`yt-dlp` installation guide](https://github.com/yt-dlp/yt-dlp/wiki/Installation)
for every supported installation method.

## macOS

1. Open Terminal.

2. Install `yt-dlp`. With [Homebrew](https://brew.sh/):

   ```bash
   brew install yt-dlp
   ```

   Alternatively, install it with Python:

   ```bash
   python3 -m pip install -U "yt-dlp[default]"
   ```

3. Change to the directory containing the script and make it executable. The
   second command is harmless if it is already executable:

   ```bash
   cd /path/to/youtube-manifest-generator
   chmod +x playlist-generator.sh
   ```

4. Run it with the playlist URL in quotes:

   ```bash
   ./playlist-generator.sh 'https://www.youtube.com/playlist?list=YOUR_PLAYLIST_ID'
   ```

## Linux

1. Open a terminal.

2. Install `yt-dlp`. One distribution-independent option is the official
   release binary:

   ```bash
   mkdir -p "$HOME/.local/bin"
   curl -L https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp -o "$HOME/.local/bin/yt-dlp"
   chmod a+rx "$HOME/.local/bin/yt-dlp"
   export PATH="$HOME/.local/bin:$PATH"
   ```

   To make that `PATH` change persist, add this line to `~/.bashrc` or the
   startup file for your shell:

   ```bash
   export PATH="$HOME/.local/bin:$PATH"
   ```

   You can instead use a supported package manager. Examples from the official
   installation guide include:

   ```bash
   # Homebrew on Linux
   brew install yt-dlp

   # Arch Linux
   sudo pacman -Syu yt-dlp

   # Snap
   sudo snap install --edge yt-dlp

   # Alpine Linux
   doas apk -U add yt-dlp
   ```

3. Change to the project directory, make the script executable, and run it:

   ```bash
   cd /path/to/youtube-manifest-generator
   chmod +x playlist-generator.sh
   ./playlist-generator.sh 'https://www.youtube.com/playlist?list=YOUR_PLAYLIST_ID'
   ```

## Windows

The PowerShell version runs natively on Windows. It does not require WSL, Git
Bash, or a Unix-like environment.

1. Open PowerShell and install `yt-dlp` with Windows Package Manager:

   ```powershell
   winget install --source winget --id yt-dlp.yt-dlp
   ```

   Scoop and Chocolatey are also supported:

   ```powershell
   scoop install yt-dlp
   # or
   choco install yt-dlp
   ```

2. Close and reopen PowerShell so it can find the newly installed command, then
   verify the installation:

   ```powershell
   yt-dlp --version
   ```

3. Change to the directory containing the scripts:

   ```powershell
   cd C:\Users\YourName\Downloads\youtube-manifest-generator
   ```

4. Run the PowerShell script with the playlist URL in quotes:

   ```powershell
   .\playlist-generator.ps1 'https://www.youtube.com/playlist?list=YOUR_PLAYLIST_ID'
   ```

   If Windows reports that script execution is disabled, allow scripts only
   for the current PowerShell process, then run it again:

   ```powershell
   Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
   .\playlist-generator.ps1 'https://www.youtube.com/playlist?list=YOUR_PLAYLIST_ID'
   ```

   This temporary execution-policy change ends when you close that PowerShell
   window.

## Usage notes

- Always quote the playlist URL. An unquoted `&` has a special meaning in Bash
  and in newer versions of PowerShell.
- Both `youtube.com/playlist?list=...` and
  `youtube.com/watch?v=...&list=...` URLs are accepted.
- Unless `-o` or `--output` is used, the output filename comes from the URL's
  `list` parameter and is written to the current directory.
- Private, deleted, or otherwise unavailable videos may not have a duration.
  The script prints a warning and skips those entries.
- The output file is replaced only after a valid, non-empty manifest has been
  generated.

## Troubleshooting

### `yt-dlp` is not installed

Install it using the instructions for your operating system, then open a new
terminal and verify that it is available:

```bash
yt-dlp --version
```

### `Permission denied` on macOS or Linux

Make the script executable:

```bash
chmod +x playlist-generator.sh
```

You can also invoke it explicitly with Bash:

```bash
bash playlist-generator.sh 'https://www.youtube.com/playlist?list=YOUR_PLAYLIST_ID'
```

### YouTube extraction errors

YouTube changes frequently. Update `yt-dlp` using the same installation method
you originally used, then try again. Common update commands include:

```bash
brew upgrade yt-dlp
python3 -m pip install -U "yt-dlp[default]"
yt-dlp -U
```
