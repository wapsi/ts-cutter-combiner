# ts-cutter-combiner
TS Cut-Point Editor (ts_cutter_ui.py) is a lightweight Python/Tkinter GUI tool that controls mpv to mark lossless cut intervals (START-END) and pairs with cut_and_combine_from_cutsfile.sh to slice and join .ts recordings without re-encoding.

Background: LosslessCut is a great project for quick stream-copied edits, but complex broadcast .ts captures — such as long HEVC/H.265 transport streams with multiple DVB subtitle and teletext tracks — can cause preview timeouts, seeking issues, or stream-copy limitations with broadcast metadata. Driving mpv directly for playback and scrubbing while delegating stream-copied cutting and concatenation to ffmpeg avoids GUI preview bottlenecks and keeps all streams intact.

What It Does

- Playback and seeking: Launches mpv with an IPC socket, displays current time and duration, and provides a timeline slider, play/pause, and relative seek buttons (-60s to +60s).

- Cut-point management: Lets you set segment start (S) and end (E) points, delete selected intervals (Del), clear all intervals, double-click a segment to jump to its start, and toggle millisecond formatting.

- Input and export workflow: Prompts for input video and cuts file paths in the GUI if omitted on the command line, writes HH:MM:SS-HH:MM:SS (or .mmm) lines to the cuts file on Done, and optionally asks for an output .ts path (with overwrite confirmation) before running cut_and_combine_from_cutsfile.sh inside xterm.

cut_and_combine_from_cutsfile.sh and How to Use It

cut_and_combine_from_cutsfile.sh is the companion Bash script located in the same directory as ts_cutter_ui.py. It reads a timestamp list (START-END per line), extracts each segment from the source .ts file using ffmpeg with -map 0 -c copy (preserving HEVC video, audio, DVB subtitles, and teletext tracks without re-encoding), and concatenates multiple segments into a single output .ts file.

Standalone CLI usage (Bash):

    ./cut_and_combine_from_cutsfile.sh <input.ts> <cuts.txt> <output.ts>

Example cuts.txt format:

    00:03:03-00:25:22
    00:28:01-01:02:33

Integrated GUI usage: When you click Done in ts_cutter_ui.py and choose to create the finished video file, it saves the cuts file, prompts for the output .ts location (checking for existing files and asking before overwriting), and runs cut_and_combine_from_cutsfile.sh with those three arguments in an xterm window.

## Requirements for ts_cutter_ui.py (Python Script)

- Python 3: Python 3.10 or newer (uses built-in X | Y union type hints such as float | None and tuple[str, str] | None).

- Python Standard Library Modules (no external pip packages needed):

  - json, os, shlex, socket, subprocess, sys, tempfile, time
  - tkinter (tkinter, filedialog, messagebox, ttk) — on Debian/Ubuntu systems this may require installing the python3-tk system package.

External Runtime Tools:

- mpv: Media player with IPC socket support (--input-ipc-server) for video playback, scrubbing, and DVB subtitle/teletext rendering.

- xterm: Terminal emulator used when launching cut_and_combine_from_cutsfile.sh interactively from the GUI.

## Requirements for cut_and_combine_from_cutsfile.sh (Bash Script)

- Shell & Core Utilities: POSIX/GNU Bash (#!/usr/bin/env bash) with standard coreutils (dirname, pwd, mktemp, rm, tr, printf, mv).

- ffmpeg: Must be installed and available in PATH, supporting MPEG-TS demuxing/muxing, -map 0 -c copy stream copying for HEVC/H.265 and DVB subtitle/teletext streams, and the concat demuxer.

## AI-Assisted Coding

This toolset (ts_cutter_ui.py and cut_and_combine_from_cutsfile.sh) was developed iteratively with AI assistance—combining AI-generated code and debugging fixes with manual testing, workflow refinement, and integration against real broadcast .ts captures.
