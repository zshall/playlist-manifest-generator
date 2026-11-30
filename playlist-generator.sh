#!/usr/bin/env bash

set -euo pipefail

readonly INSTALL_URL="https://github.com/yt-dlp/yt-dlp/wiki/Installation"

usage() {
  printf 'Usage: %s <youtube-playlist-url>\n' "${0##*/}" >&2
}

if [[ $# -ne 1 ]]; then
  usage
  exit 2
fi

if ! command -v yt-dlp >/dev/null 2>&1; then
  cat >&2 <<EOF
Error: yt-dlp is required but was not found.

Installation options:
  Homebrew:  brew install yt-dlp
  pipx:      pipx install yt-dlp
  pip:       python3 -m pip install -U "yt-dlp[default]"

See the official installation guide for other platforms and methods:
  ${INSTALL_URL}
EOF
  exit 1
fi

playlist_url=$1

# YouTube playlist IDs are safe filename characters. Extract the `list` query
# parameter without requiring another URL-parsing dependency.
if [[ $playlist_url =~ (^|[?\&])list=([^\&#]+) ]]; then
  playlist_id=${BASH_REMATCH[2]}
else
  printf 'Error: URL does not contain a playlist ID in a "list" query parameter.\n' >&2
  usage
  exit 2
fi

if [[ ! $playlist_id =~ ^[A-Za-z0-9_-]+$ ]]; then
  printf 'Error: playlist ID contains unexpected characters: %s\n' "$playlist_id" >&2
  exit 2
fi

output_file="${playlist_id}.json"
entries_file=$(mktemp "${TMPDIR:-/tmp}/playlist-generator.entries.XXXXXX")
output_temp=$(mktemp "./.${playlist_id}.json.XXXXXX")

cleanup() {
  rm -f "$entries_file" "$output_temp"
}
trap cleanup EXIT

# --yes-playlist is needed when the input is a watch URL containing a playlist.
# Flat extraction retrieves playlist metadata without downloading any videos.
if ! yt-dlp \
  --yes-playlist \
  --flat-playlist \
  --print $'%(id)s\t%(duration)s' \
  -- "$playlist_url" >"$entries_file"; then
  printf 'Error: yt-dlp could not read the playlist.\n' >&2
  exit 1
fi

if [[ ! -s $entries_file ]]; then
  printf 'Error: yt-dlp returned no videos for playlist %s.\n' "$playlist_id" >&2
  exit 1
fi

printf '[\n' >"$output_temp"
first=true
count=0
skipped=0

while IFS=$'\t' read -r video_id duration; do
  if [[ ! $video_id =~ ^[A-Za-z0-9_-]+$ ]]; then
    printf 'Error: yt-dlp returned an invalid or missing video ID.\n' >&2
    exit 1
  fi

  if [[ -z $duration || $duration == NA || $duration == none || $duration == null ]]; then
    printf 'Warning: skipping video %s because its duration is unavailable.\n' \
      "$video_id" >&2
    ((skipped += 1))
    continue
  fi

  if [[ ! $duration =~ ^[0-9]+([.][0-9]+)?$ ]]; then
    printf 'Error: video %s has an invalid duration: %s\n' \
      "$video_id" "$duration" >&2
    exit 1
  fi

  if [[ $first == false ]]; then
    printf ',\n' >>"$output_temp"
  fi

  printf '  {"id":"%s","duration":%s}' "$video_id" "$duration" \
    >>"$output_temp"
  first=false
  ((count += 1))
done <"$entries_file"

if ((count == 0)); then
  printf 'Error: no playlist videos had an available duration.\n' >&2
  exit 1
fi

printf '\n]\n' >>"$output_temp"
mv "$output_temp" "$output_file"

printf 'Wrote %s video(s) to %s\n' "$count" "$output_file"
if ((skipped > 0)); then
  printf 'Skipped %s video(s) with unavailable durations.\n' "$skipped" >&2
fi
