#!/usr/bin/env bash

set -euo pipefail

readonly INSTALL_URL="https://github.com/yt-dlp/yt-dlp/wiki/Installation"

usage() {
  printf 'Usage: %s [--format youtube-playlist|loop] <youtube-playlist-url>\n' \
    "${0##*/}" >&2
}

format=youtube-playlist
playlist_url=

while (($# > 0)); do
  case $1 in
    --format)
      if (($# < 2)); then
        printf 'Error: --format requires a value.\n' >&2
        usage
        exit 2
      fi
      format=$2
      shift 2
      ;;
    --format=*)
      format=${1#--format=}
      shift
      ;;
    -h | --help)
      usage
      exit 0
      ;;
    -*)
      printf 'Error: unknown option: %s\n' "$1" >&2
      usage
      exit 2
      ;;
    *)
      if [[ -n $playlist_url ]]; then
        printf 'Error: only one playlist URL may be provided.\n' >&2
        usage
        exit 2
      fi
      playlist_url=$1
      shift
      ;;
  esac
done

if [[ -z $playlist_url ]]; then
  usage
  exit 2
fi

if [[ $format != youtube-playlist && $format != loop ]]; then
  printf 'Error: unsupported format: %s\n' "$format" >&2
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

if [[ $format == youtube-playlist ]]; then
  printf '[\n' >"$output_temp"
else
  printf '{\n  "version": 1,\n  "content": [\n' >"$output_temp"
fi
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

  if [[ $format == youtube-playlist ]]; then
    printf '  {"id":"%s","duration":%s}' "$video_id" "$duration" \
      >>"$output_temp"
  else
    printf '    {\n' >>"$output_temp"
    printf '      "engine": "video",\n' >>"$output_temp"
    printf '      "props": "https://www.youtube.com/watch?v=%s",\n' \
      "$video_id" >>"$output_temp"
    printf '      "duration": %s\n' "$duration" >>"$output_temp"
    printf '    }' >>"$output_temp"
  fi
  first=false
  ((count += 1))
done <"$entries_file"

if ((count == 0)); then
  printf 'Error: no playlist videos had an available duration.\n' >&2
  exit 1
fi

if [[ $format == youtube-playlist ]]; then
  printf '\n]\n' >>"$output_temp"
else
  printf '\n  ]\n}\n' >>"$output_temp"
fi
mv "$output_temp" "$output_file"

printf 'Wrote %s video(s) to %s\n' "$count" "$output_file"
if ((skipped > 0)); then
  printf 'Skipped %s video(s) with unavailable durations.\n' "$skipped" >&2
fi
