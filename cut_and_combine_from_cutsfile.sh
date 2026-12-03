#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 3 ]]; then
  echo "Usage: $0 <input.ts> <cuts.txt> <output.ts>"
  echo "Example cuts.txt format:"
  echo "  00:03:03-00:25:22"
  echo "  00:28:01-01:02:33"
  exit 1
fi

INPUT="$1"
CUTS_FILE="$2"
OUTPUT="$3"

if [[ ! -f "$INPUT" ]]; then
  echo "Error: Input file not found: $INPUT" >&2
  exit 1
fi

if [[ ! -f "$CUTS_FILE" ]]; then
  echo "Error: Cuts file not found: $CUTS_FILE" >&2
  exit 1
fi

OUT_DIR="$(cd "$(dirname "$OUTPUT")" && pwd)"
WORKDIR="$(mktemp -d -p "$OUT_DIR" .cut_ts_tmp.XXXXXX)"
trap 'rm -rf "$WORKDIR"' EXIT

CONCAT_LIST="$WORKDIR/concat.txt"
: > "$CONCAT_LIST"

idx=0
while IFS= read -r raw_line || [[ -n "$raw_line" ]]; do
  # Strip comments (#...) and whitespace
  line="${raw_line%%#*}"
  line="$(echo "$line" | tr -d '[:space:]')"
  [[ -z "$line" ]] && continue

  if [[ "$line" != *-* ]]; then
    echo "Error: Invalid range format '$raw_line' (expected START-END)" >&2
    exit 1
  fi

  start="${line%%-*}"
  end="${line#*-}"

  part_name=$(printf "part_%03d.ts" "$idx")
  part_file="$WORKDIR/$part_name"
  echo "[$idx] Extracting $start -> $end ..."

  ffmpeg -y -hide_banner -loglevel error -stats \
    -fflags +genpts -err_detect ignore_err \
    -ss "$start" -to "$end" \
    -i "$INPUT" \
    -map 0 -c copy -avoid_negative_ts make_zero \
    "$part_file"

  printf "file '%s'\n" "$part_name" >> "$CONCAT_LIST"
  idx=$((idx + 1))
done < "$CUTS_FILE"

if [[ "$idx" -eq 0 ]]; then
  echo "Error: No valid timestamp ranges found in $CUTS_FILE" >&2
  exit 1
elif [[ "$idx" -eq 1 ]]; then
  mv "$WORKDIR/part_000.ts" "$OUTPUT"
else
  echo "Joining $idx segments into $OUTPUT ..."
  ffmpeg -hide_banner -loglevel error -stats \
    -fflags +genpts \
    -f concat -safe 0 -i "$CONCAT_LIST" \
    -map 0 -c copy -mpegts_copyts 1 \
    "$OUTPUT"
fi

echo "Done: $OUTPUT"
