#!/usr/bin/env python3
import json
import os
import shlex
import socket
import subprocess
import sys
import tempfile
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk


def format_ts(seconds: float | None, include_ms: bool = False) -> str:
    if seconds is None or seconds < 0:
        seconds = 0.0
    total_ms = int(round(seconds * 1000))
    ms = total_ms % 1000
    total_sec = total_ms // 1000
    h = total_sec // 3600
    m = (total_sec % 3600) // 60
    s = total_sec % 60
    if include_ms:
        return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"
    return f"{h:02d}:{m:02d}:{s:02d}"


class MpvIpcClient:
    def __init__(self, video_path: str):
        self.video_path = video_path
        tmp_dir = tempfile.mkdtemp(prefix="mpv_cut_")
        self.sock_path = os.path.join(tmp_dir, "mpv.sock")
        self.proc = subprocess.Popen(
            [
                "mpv",
                "--idle=no",
                "--osd-level=3",
                "--osd-fractions",
                f"--input-ipc-server={self.sock_path}",
                self.video_path,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self._req_id = 1
        self._wait_for_socket()

    def _wait_for_socket(self, timeout: float = 8.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError("mpv exited immediately on startup.")
            if os.path.exists(self.sock_path):
                try:
                    self.get_property("time-pos")
                    return
                except Exception:
                    pass
            time.sleep(0.05)

    def command(self, *args) -> dict:
        if self.proc.poll() is not None:
            raise RuntimeError("mpv is not running.")
        payload = {"command": list(args), "request_id": self._req_id}
        self._req_id += 1
        raw = (json.dumps(payload) + "\n").encode("utf-8")

        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(1.0)
            sock.connect(self.sock_path)
            sock.sendall(raw)
            buf = b""
            while b"\n" not in buf:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                buf += chunk

        for line in buf.decode("utf-8", errors="ignore").splitlines():
            line = line.strip()
            if not line:
                continue
            data = json.loads(line)
            if data.get("request_id") == payload["request_id"]:
                return data
        return {}

    def get_property(self, name: str):
        resp = self.command("get_property", name)
        if resp.get("error") == "success":
            return resp.get("data")
        return None

    def set_property(self, name: str, value) -> None:
        self.command("set_property", name, value)

    def seek(self, offset_sec: float, mode: str = "relative") -> None:
        self.command("seek", offset_sec, mode)

    def close(self) -> None:
        try:
            if self.proc.poll() is None:
                self.command("quit")
                self.proc.wait(timeout=2)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass
        try:
            if os.path.exists(self.sock_path):
                os.unlink(self.sock_path)
            sock_dir = os.path.dirname(self.sock_path)
            if os.path.isdir(sock_dir):
                os.rmdir(sock_dir)
        except Exception:
            pass


class CutterApp:
    def __init__(self, root: tk.Tk, video_path: str, output_path: str):
        self.root = root
        self.video_path = os.path.abspath(video_path)
        self.output_path = os.path.abspath(output_path)
        self.script_dir = os.path.dirname(os.path.abspath(__file__))

        self.root.title("TS Cut-Point Editor (mpv)")
        self.root.geometry("720x580")
        self.root.minsize(640, 500)

        # List of dicts: {"start": float, "end": float | None}
        self.segments: list[dict] = []
        self.duration: float = 0.0
        self.current_pos: float = 0.0
        self._scrubbing = False

        self.mpv = MpvIpcClient(self.video_path)
        dur = self.mpv.get_property("duration")
        if isinstance(dur, (int, float)) and dur > 0:
            self.duration = float(dur)

        self._build_ui()
        self._bind_keys()
        self._poll_mpv()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    def _build_ui(self) -> None:
        pad = {"padx": 8, "pady": 6}

        top = ttk.Frame(self.root)
        top.pack(fill="x", **pad)
        self.video_lbl = ttk.Label(top, text=f"File: {os.path.basename(self.video_path)}")
        self.video_lbl.pack(anchor="w")
        self.target_lbl = ttk.Label(top, text=f"Cuts file: {self.output_path}")
        self.target_lbl.pack(anchor="w")

        # Timeline and current time
        seek_frame = ttk.LabelFrame(self.root, text="Playback and seeking")
        seek_frame.pack(fill="x", **pad)

        self.time_var = tk.StringVar(value="00:00:00 / 00:00:00")
        ttk.Label(seek_frame, textvariable=self.time_var, font=("TkFixedFont", 11, "bold")).pack(
            anchor="w", padx=8, pady=(4, 0)
        )

        self.scale = ttk.Scale(
            seek_frame,
            from_=0.0,
            to=max(self.duration, 1.0),
            orient="horizontal",
            command=self._on_scale_change,
        )
        self.scale.pack(fill="x", padx=8, pady=4)
        self.scale.bind("<ButtonPress-1>", lambda _e: setattr(self, "_scrubbing", True))
        self.scale.bind("<ButtonRelease-1>", self._on_scale_release)

        # Playback and seek buttons
        ctrl = ttk.Frame(seek_frame)
        ctrl.pack(fill="x", padx=8, pady=(0, 6))

        ttk.Button(ctrl, text="Play / Pause", command=self.toggle_pause).pack(side="left", padx=2)
        for label, delta in [
            ("-60s", -60.0),
            ("-10s", -10.0),
            ("-1s", -1.0),
            ("+1s", 1.0),
            ("+10s", 10.0),
            ("+60s", 60.0),
        ]:
            ttk.Button(ctrl, text=label, command=lambda d=delta: self.mpv.seek(d, "relative")).pack(
                side="left", padx=2
            )

        # Cut-point buttons
        cut_ctrl = ttk.Frame(self.root)
        cut_ctrl.pack(fill="x", **pad)

        ttk.Button(cut_ctrl, text="Set START (S)", command=self.set_start).pack(side="left", padx=4)
        ttk.Button(cut_ctrl, text="Set END (E)", command=self.set_end).pack(side="left", padx=4)
        ttk.Button(cut_ctrl, text="Delete selected (Del)", command=self.delete_selected).pack(
            side="left", padx=4
        )
        ttk.Button(cut_ctrl, text="Clear all", command=self.clear_all).pack(side="left", padx=4)

        self.include_ms_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            cut_ctrl,
            text="Milliseconds (.mmm)",
            variable=self.include_ms_var,
            command=self._refresh_list,
        ).pack(side="right", padx=4)

        # Cut segments list
        list_frame = ttk.LabelFrame(self.root, text="Cut segments (kept ranges)")
        list_frame.pack(fill="both", expand=True, **pad)

        self.listbox = tk.Listbox(list_frame, font=("TkFixedFont", 10), selectmode=tk.SINGLE)
        self.listbox.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=6)
        self.listbox.bind("<Double-Button-1>", self._jump_to_segment_start)

        sb = ttk.Scrollbar(list_frame, orient="vertical", command=self.listbox.yview)
        sb.pack(side="right", fill="y", padx=(0, 8), pady=6)
        self.listbox.config(yscrollcommand=sb.set)

        # Bottom bar: target file and Done
        bottom = ttk.Frame(self.root)
        bottom.pack(fill="x", padx=8, pady=(4, 10))

        ttk.Button(bottom, text="Change cuts file...", command=self.choose_output).pack(
            side="left", padx=4
        )
        ttk.Button(bottom, text="Done", command=self.finish).pack(side="right", padx=4)

    def _bind_keys(self) -> None:
        self.root.bind("<s>", lambda _e: self.set_start())
        self.root.bind("<S>", lambda _e: self.set_start())
        self.root.bind("<e>", lambda _e: self.set_end())
        self.root.bind("<E>", lambda _e: self.set_end())
        self.root.bind("<Delete>", lambda _e: self.delete_selected())
        self.root.bind("<space>", lambda _e: self.toggle_pause())

    def _on_scale_change(self, val_str: str) -> None:
        if self._scrubbing:
            pos = float(val_str)
            self.time_var.set(f"{format_ts(pos)} / {format_ts(self.duration)}")

    def _on_scale_release(self, _event) -> None:
        pos = float(self.scale.get())
        self.mpv.seek(pos, "absolute")
        self._scrubbing = False

    def toggle_pause(self) -> None:
        paused = self.mpv.get_property("pause")
        self.mpv.set_property("pause", not bool(paused))

    def set_start(self) -> None:
        pos = self.current_pos
        if self.segments and self.segments[-1]["end"] is None:
            self.segments[-1]["start"] = pos
        else:
            self.segments.append({"start": pos, "end": None})
        self._refresh_list(select_index=len(self.segments) - 1)

    def set_end(self) -> None:
        pos = self.current_pos
        if not self.segments:
            messagebox.showwarning("Missing start", "Set a START point first (S).")
            return
        if self.segments[-1]["end"] is None:
            target_idx = len(self.segments) - 1
        else:
            sel = self.listbox.curselection()
            target_idx = sel[0] if sel else len(self.segments) - 1

        start_val = self.segments[target_idx]["start"]
        if pos <= start_val:
            messagebox.showwarning(
                "Invalid end",
                f"END ({format_ts(pos)}) is before START ({format_ts(start_val)}).",
            )
            return
        self.segments[target_idx]["end"] = pos
        self._refresh_list(select_index=target_idx)

    def delete_selected(self) -> None:
        sel = self.listbox.curselection()
        if not sel:
            return
        idx = sel[0]
        del self.segments[idx]
        next_idx = min(idx, len(self.segments) - 1) if self.segments else None
        self._refresh_list(select_index=next_idx)

    def clear_all(self) -> None:
        self.segments.clear()
        self._refresh_list()

    def _jump_to_segment_start(self, _event) -> None:
        sel = self.listbox.curselection()
        if not sel:
            return
        seg = self.segments[sel[0]]
        self.mpv.seek(seg["start"], "absolute")

    def _fmt_segment(self, seg: dict) -> str:
        ms = self.include_ms_var.get()
        s_str = format_ts(seg["start"], include_ms=ms)
        if seg["end"] is None:
            return f"{s_str}-<OPEN>"
        e_str = format_ts(seg["end"], include_ms=ms)
        return f"{s_str}-{e_str}"

    def _refresh_list(self, select_index: int | None = None) -> None:
        self.listbox.delete(0, tk.END)
        for i, seg in enumerate(self.segments, start=1):
            self.listbox.insert(tk.END, f"{i:02d}. {self._fmt_segment(seg)}")
        if select_index is not None and 0 <= select_index < len(self.segments):
            self.listbox.selection_set(select_index)
            self.listbox.see(select_index)

    def choose_output(self) -> None:
        path = filedialog.asksaveasfilename(
            title="Save cuts file",
            initialdir=os.path.dirname(self.output_path),
            initialfile=os.path.basename(self.output_path),
            defaultextension=".txt",
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")],
        )
        if path:
            self.output_path = os.path.abspath(path)
            self.target_lbl.config(text=f"Cuts file: {self.output_path}")

    def _write_cuts_file(self) -> bool:
        ms = self.include_ms_var.get()
        lines = [
            f"{format_ts(s['start'], include_ms=ms)}-{format_ts(s['end'], include_ms=ms)}"
            for s in self.segments
        ]
        try:
            out_dir = os.path.dirname(self.output_path)
            os.makedirs(out_dir, exist_ok=True)
            with open(self.output_path, "w", encoding="utf-8") as f:
                if lines:
                    f.write("\n".join(lines) + "\n")
            return True
        except OSError as exc:
            messagebox.showerror("Save error", f"Failed to write cuts file:\n{exc}")
            return False

    def _launch_in_xterm(self, cut_script: str, final_video_path: str) -> None:
        cmd_str = (
            f"cd {shlex.quote(self.script_dir)} && "
            f"{shlex.quote(cut_script)} "
            f"{shlex.quote(self.video_path)} "
            f"{shlex.quote(self.output_path)} "
            f"{shlex.quote(final_video_path)}"
        )
        subprocess.Popen(["xterm", "-hold", "-e", "bash", "-lc", cmd_str])

    def finish(self) -> None:
        incomplete = [s for s in self.segments if s["end"] is None]
        if incomplete:
            messagebox.showwarning(
                "Incomplete segment",
                "At least one segment has no END point. Set an end point or delete the incomplete segment.",
            )
            return

        if not self._write_cuts_file():
            return

        create_video = messagebox.askyesno(
            "Execute cut",
            f"Cut timestamps have been saved to:\n{self.output_path}\n\n"
            "Do you want to only save the timestamps to the target file (No), or also create "
            "the finished video file according to the cut timestamps (Yes)?",
        )

        if not create_video:
            self.on_close()
            return

        cut_script = os.path.join(self.script_dir, "cut_and_combine_from_cutsfile.sh")
        if not os.path.isfile(cut_script):
            messagebox.showerror(
                "Script missing",
                f"Script not found in directory:\n{cut_script}",
            )
            return

        base_name, _ = os.path.splitext(os.path.basename(self.video_path))
        default_final = os.path.join(os.path.dirname(self.video_path), f"{base_name}_final.ts")

        final_video_path = filedialog.asksaveasfilename(
            title="Select output video file location",
            initialdir=os.path.dirname(default_final),
            initialfile=os.path.basename(default_final),
            defaultextension=".ts",
            filetypes=[("MPEG-TS files", "*.ts"), ("All files", "*.*")],
        )
        if not final_video_path:
            return

        final_video_path = os.path.abspath(final_video_path)

        if os.path.exists(final_video_path):
            overwrite = messagebox.askyesno(
                "File already exists",
                f"Target file already exists:\n{final_video_path}\n\nDo you want to overwrite it?",
            )
            if not overwrite:
                return

        self._launch_in_xterm(cut_script, final_video_path)
        self.on_close()

    def _poll_mpv(self) -> None:
        try:
            if self.mpv.proc.poll() is not None:
                self.on_close()
                return
            pos = self.mpv.get_property("time-pos")
            dur = self.mpv.get_property("duration")
            if isinstance(dur, (int, float)) and dur > 0 and abs(dur - self.duration) > 0.5:
                self.duration = float(dur)
                self.scale.config(to=self.duration)
            if isinstance(pos, (int, float)):
                self.current_pos = float(pos)
                if not self._scrubbing:
                    self.scale.set(self.current_pos)
                    self.time_var.set(
                        f"{format_ts(self.current_pos)} / {format_ts(self.duration)}"
                    )
        except Exception:
            pass
        self.root.after(200, self._poll_mpv)

    def on_close(self) -> None:
        self.mpv.close()
        self.root.destroy()


def prompt_inputs_gui(root: tk.Tk) -> tuple[str, str] | None:
    video_path = filedialog.askopenfilename(
        parent=root,
        title="Select source video file (.ts)",
        filetypes=[("Transport Stream files", "*.ts"), ("All files", "*.*")],
    )
    if not video_path:
        return None

    video_path = os.path.abspath(video_path)
    video_dir = os.path.dirname(video_path)
    base_name, _ = os.path.splitext(os.path.basename(video_path))
    default_cuts = os.path.join(video_dir, f"{base_name}_cuts.txt")

    cuts_path = filedialog.asksaveasfilename(
        parent=root,
        title="Select target cuts file",
        initialdir=video_dir,
        initialfile=os.path.basename(default_cuts),
        defaultextension=".txt",
        filetypes=[("Text files", "*.txt"), ("All files", "*.*")],
    )
    if not cuts_path:
        return None

    return video_path, os.path.abspath(cuts_path)


def main() -> None:
    root = tk.Tk()
    root.withdraw()

    if len(sys.argv) >= 2:
        video_path = sys.argv[1]
        if not os.path.isfile(video_path):
            messagebox.showerror(
                "Error",
                f"Video file not found:\n{video_path}",
                parent=root,
            )
            root.destroy()
            sys.exit(1)
        video_path = os.path.abspath(video_path)
    else:
        picked = prompt_inputs_gui(root)
        if not picked:
            root.destroy()
            sys.exit(0)
        video_path, output_path = picked
        root.deiconify()
        CutterApp(root, video_path, output_path)
        root.mainloop()
        return

    if len(sys.argv) >= 3:
        output_path = os.path.abspath(sys.argv[2])
    else:
        base_dir = os.path.dirname(video_path)
        base_name, _ = os.path.splitext(os.path.basename(video_path))
        output_path = os.path.join(base_dir, f"{base_name}_cuts.txt")

    root.deiconify()
    CutterApp(root, video_path, output_path)
    root.mainloop()


if __name__ == "__main__":
    main()
