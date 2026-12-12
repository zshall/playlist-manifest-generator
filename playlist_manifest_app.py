import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
from queue import Empty, SimpleQueue
from time import strftime
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from archive_manifest import parse_identifier, read_archive
from manifest_files import loop_manifest, write_json
from operation import Operation
from youtube_manifest import LOOP, YOUTUBE_PLAYLIST, playlist_id, read_youtube, youtube_loop
from ytdlp import YtDlp


APP_NAME = "Playlist Manifest Generator"
MIN_WINDOW_HEIGHT = 570
BACKGROUND = "#f1f4f8"
PANEL = "#ffffff"
TEXT = "#17273a"
MUTED = "#465b71"
ACCENT = "#245eb5"


def configure_styles(root):
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", font="TkDefaultFont", foreground=TEXT, background=PANEL)
    style.configure("Shell.TFrame", background=BACKGROUND)
    style.configure("Shell.TCheckbutton", background=BACKGROUND)
    style.configure("TNotebook", background=BACKGROUND, borderwidth=0, tabmargins=(0, 0, 0, 0))
    style.configure("TNotebook.Tab", padding=(18, 9), background="#e1e8f0")
    style.map("TNotebook.Tab", padding=[],
              background=[("selected", PANEL), ("active", "#e9eff7")])
    style.configure("TEntry", padding=7)
    style.configure("TButton", padding=(12, 7))
    style.configure("Primary.TButton", background=ACCENT, foreground=PANEL, bordercolor=ACCENT,
                    lightcolor=ACCENT, darkcolor=ACCENT)
    style.map("Primary.TButton", background=[("disabled", "#dee6ef"), ("active", "#174b95")],
              foreground=[("disabled", MUTED), ("!disabled", PANEL)],
              focuscolor=[("focus", PANEL)])
    style.configure("Heading.TLabel", font=("Segoe UI", 11, "bold"))
    style.configure("Hint.TLabel", foreground=MUTED)
    style.configure("Status.TLabel", foreground=MUTED, background=BACKGROUND)
    style.configure("Horizontal.TProgressbar", background=ACCENT)


class ProviderTab(ttk.Frame):
    def __init__(self, app, name, source_label, hint, parse_source):
        super().__init__(app.tabs, padding=(22, 20))
        self.app = app
        self.name = name
        self.parse_source = parse_source
        self.source = tk.StringVar(self)
        self.output = tk.StringVar(self)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(8, weight=1)

        ttk.Label(self, text=source_label, style="Heading.TLabel").grid(row=0, column=0, sticky="w")
        self.source_entry = ttk.Entry(self, textvariable=self.source)
        self.source_entry.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(5, 4))
        ttk.Label(self, text=hint, style="Hint.TLabel", wraplength=480).grid(
            row=2, column=0, columnspan=2, sticky="w", pady=(0, 16))

        ttk.Label(self, text="Output file", style="Heading.TLabel").grid(row=3, column=0, sticky="w")
        self.output_entry = ttk.Entry(self, textvariable=self.output)
        self.output_entry.grid(row=4, column=0, sticky="ew", pady=(5, 0))
        self.browse_button = ttk.Button(self, text="Browse…", command=self.browse)
        self.browse_button.grid(row=4, column=1, sticky="ew", padx=(8, 0), pady=(5, 0))
        self.save_button = ttk.Button(self, text="Generate manifest", style="Primary.TButton",
                                      command=lambda: app.generate(self))
        self.save_button.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(14, 0))
        ttk.Separator(self).grid(row=6, column=0, columnspan=2, sticky="ew", pady=16)

        self.preview_title = ttk.Label(self, style="Heading.TLabel")
        self.preview_title.grid(row=7, column=0, sticky="w", pady=(0, 6))
        ttk.Button(self, text="Copy", command=self.copy_preview).grid(
            row=7, column=1, sticky="e", pady=(0, 6))
        self.preview = tk.Text(self, height=7, width=1, wrap="word", font="TkFixedFont",
                               background="#eef3f9", foreground=TEXT, relief="flat",
                               padx=12, pady=10, takefocus=True)
        self.preview.grid(row=8, column=0, columnspan=2, sticky="nsew")
        self.show_preview(app.youtube_format if self.name == "YouTube" else LOOP)
        self.source_entry.bind("<Return>", lambda event: self.save_button.invoke())
        self.output_entry.bind("<Return>", lambda event: self.save_button.invoke())

    def browse(self, identifier=None):
        current = Path(self.output.get().strip() or "")
        if identifier is None and self.source.get().strip():
            try:
                identifier = self.parse_source(self.source.get().strip())
            except (argparse.ArgumentTypeError, ValueError):
                pass  # The output can be chosen before the source is valid.
        parent = Path.home() / "Documents"
        for folder in (self.app.last_save_folder, current.parent):
            try:
                if folder is not None and folder.is_absolute() and folder.is_dir():
                    parent = folder
                    break
            except OSError:
                continue  # The previous export folder may be unavailable.
        selection = filedialog.asksaveasfilename(
            parent=self.app.root, title="Choose a manifest file", initialdir=parent,
            initialfile=current.name or f"{identifier or 'playlist'}.json",
            filetypes=[("JSON manifests", "*.json"), ("All files", "*.*")],
            defaultextension=".json", confirmoverwrite=False,
        )
        if selection:
            self.output.set(selection)
        return selection

    def show_preview(self, output_format, title=None, filename=None, first_video=None):
        if output_format == YOUTUBE_PLAYLIST:
            heading = "YouTube playlist manifest preview"
            example = json.dumps([first_video or {"id": "qeMFqkcPYcg", "duration": 215}], indent=2)
        else:
            heading = "TVS channel example"
            name = json.dumps(title or ("Playlist name" if self.name == "YouTube" else "Archive.org title"),
                              ensure_ascii=False)
            source = json.dumps(filename or "playlist.json", ensure_ascii=False)
            example = f"- number: 123\n  info:\n    title: {name}\n  loop:\n    src: {source}"
        self.preview_title.configure(text=heading)
        self.preview.configure(state="normal")
        self.preview.delete("1.0", "end")
        self.preview.insert("1.0", example)
        self.preview.configure(state="disabled")

    def copy_preview(self):
        self.clipboard_clear()
        self.clipboard_append(self.preview.get("1.0", "end-1c"))

    def set_busy(self, busy, active):
        state = ["disabled"] if busy else ["!disabled"]
        for widget in (self.source_entry, self.output_entry, self.browse_button):
            widget.state(state)
        self.save_button.configure(text="Stop" if active else "Generate manifest",
                                   command=self.app.stop if active else lambda: self.app.generate(self))
        self.save_button.state(["!disabled"] if active else state)


class Application:
    def __init__(self, root, app_data):
        self.root = root
        self.settings_file = app_data / "settings.json"
        settings = self.load_settings()
        youtube_format = settings.get("youtube_format")
        self.youtube_format = youtube_format if youtube_format in (LOOP, YOUTUBE_PLAYLIST) else LOOP
        saved_folder = settings.get("last_save_folder")
        self.last_save_folder = Path(saved_folder) if isinstance(saved_folder, str) and saved_folder else None
        self.downloader = YtDlp(app_data)
        self.executor = ThreadPoolExecutor(max_workers=1)
        self.progress = SimpleQueue()
        self.job = None
        self.completed = None
        self.operation = None
        self.active_provider = None

        root.title(APP_NAME)
        root.geometry("640x580")
        root.minsize(560, MIN_WINDOW_HEIGHT)
        root.protocol("WM_DELETE_WINDOW", self.close)
        configure_styles(root)
        shell = ttk.Frame(root, padding=14, style="Shell.TFrame")
        shell.pack(fill="both", expand=True)
        shell.columnconfigure(0, weight=1)
        shell.rowconfigure(0, weight=1)
        self.tabs = ttk.Notebook(shell)
        self.tabs.grid(row=0, column=0, columnspan=2, sticky="nsew")
        self.tabs.enable_traversal()
        self.youtube = ProviderTab(self, "YouTube", "YouTube playlist URL",
                                   "Paste a playlist URL or a video URL that includes a playlist.", playlist_id)
        self.archive = ProviderTab(self, "Archive.org", "Archive.org URL or identifier",
                                   "Enter a video item or collection. Saves a loop manifest.", parse_identifier)
        for provider in (self.youtube, self.archive):
            self.tabs.add(provider, text=provider.name)
        self.build_settings()

        self.status = tk.StringVar(root, "Ready")
        ttk.Label(shell, textvariable=self.status, style="Status.TLabel", wraplength=455).grid(
            row=1, column=0, sticky="w", pady=(10, 0))
        self.activity = ttk.Progressbar(shell, mode="indeterminate", length=105)
        self.activity.grid(row=1, column=1, sticky="e", pady=(10, 0))
        self.activity.grid_remove()
        self.build_log(shell)
        self.youtube.source_entry.focus_set()

    def build_log(self, shell):
        self.verbose = tk.BooleanVar(self.root)
        ttk.Checkbutton(shell, text="Verbose output", variable=self.verbose, style="Shell.TCheckbutton",
                        command=self.toggle_log).grid(row=2, column=0, sticky="w", pady=(6, 0))
        self.log_pane = ttk.Frame(shell)
        self.log_pane.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        self.log_pane.columnconfigure(0, weight=1)
        self.log_text = tk.Text(self.log_pane, height=8, width=1, wrap="word", font="TkFixedFont",
                                background=PANEL, foreground=TEXT, relief="flat", padx=8, pady=6,
                                state="disabled", takefocus=True)
        self.log_text.grid(row=0, column=0, sticky="ew")
        scrollbar = ttk.Scrollbar(self.log_pane, orient="vertical", command=self.log_text.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.log_text.configure(yscrollcommand=scrollbar.set)
        self.log_pane.grid_remove()

    def toggle_log(self):
        if self.verbose.get():
            self.log_pane.grid()
            self.root.minsize(560, MIN_WINDOW_HEIGHT + self.log_pane.winfo_reqheight() + 6)
            self.log_text.see("end")
        else:
            self.log_pane.grid_remove()
            self.root.minsize(560, MIN_WINDOW_HEIGHT)

    def append_log(self, lines, *, reset=False):
        at_end = self.log_text.yview()[1] == 1.0
        self.log_text.configure(state="normal")
        if reset:
            self.log_text.delete("1.0", "end")
        self.log_text.insert("end", "".join(f"{line}\n" for line in lines))
        self.log_text.configure(state="disabled")
        if at_end or reset:
            self.log_text.see("end")

    def set_status(self, message):
        self.status.set(message)
        self.append_log([f"{strftime('%H:%M:%S')}  {message}"])

    def build_settings(self):
        page = ttk.Frame(self.tabs, padding=(22, 20))
        page.columnconfigure(0, weight=1)
        self.tabs.add(page, text="Settings")

        ttk.Label(page, text="yt-dlp", style="Heading.TLabel").grid(row=0, column=0, sticky="w")
        self.tool_status = tk.StringVar(page)
        self.refresh_tool_status()
        ttk.Label(page, textvariable=self.tool_status, style="Hint.TLabel", wraplength=480).grid(
            row=1, column=0, sticky="w", pady=(4, 9))
        self.update_button = ttk.Button(page, text="Update yt-dlp", command=self.update_tool)
        self.update_button.grid(row=2, column=0, sticky="w")
        ttk.Separator(page).grid(row=3, column=0, sticky="ew", pady=19)

        ttk.Label(page, text="YouTube manifest format", style="Heading.TLabel").grid(row=4, column=0, sticky="w")
        self.selected_format = tk.StringVar(page, self.youtube_format)
        self.format_buttons = []
        formats = (
            (LOOP, "Loop manifest", "Includes full watch URLs and supports mixed sources in TVS."),
            (YOUTUBE_PLAYLIST, "YouTube playlist manifest", "A compact list of YouTube video IDs and durations."),
        )
        for index, (value, text, hint) in enumerate(formats):
            row = 5 + index * 2
            button = ttk.Radiobutton(page, text=text, value=value, variable=self.selected_format)
            button.grid(row=row, column=0, sticky="w", pady=(8, 3))
            self.format_buttons.append(button)
            ttk.Label(page, text=hint, style="Hint.TLabel", wraplength=435).grid(
                row=row + 1, column=0, sticky="w", padx=(21, 0))
        self.settings_button = ttk.Button(page, text="Save settings", style="Primary.TButton",
                                          command=self.save_settings)
        self.settings_button.grid(row=9, column=0, sticky="ew", pady=(18, 0))

    def load_settings(self):
        try:
            data = json.loads(self.settings_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def write_settings(self, **changes):
        settings = self.load_settings()
        settings.update(changes)
        self.settings_file.parent.mkdir(parents=True, exist_ok=True)
        write_json(self.settings_file, settings)

    def save_settings(self):
        value = self.selected_format.get()
        try:
            self.write_settings(youtube_format=value)
        except (OSError, ValueError) as error:
            self.show_error("Could not save settings", error)
            return
        if value != self.youtube_format:
            self.youtube_format = value
            self.youtube.show_preview(value)
        self.status.set("Settings saved.")

    def refresh_tool_status(self):
        installed = self.downloader.find()
        if installed is None:
            text = "yt-dlp will download automatically the first time you generate a YouTube manifest."
        elif installed == self.downloader.managed:
            text = "Using the app-managed copy in your Windows profile."
        else:
            text = "Using an existing yt-dlp. Updating installs an app-managed copy."
        self.tool_status.set(text)

    def update_tool(self):
        self.start_job(self.downloader.update, self.set_status,
                       "Could not update yt-dlp")

    def generate(self, provider):
        try:
            identifier = provider.parse_source(provider.source.get().strip())
            raw_path = provider.output.get().strip() or provider.browse(identifier)
            if not raw_path:
                return
            output = Path(raw_path).expanduser().absolute()
            if output.is_dir() or not output.parent.is_dir():
                raise ValueError("Choose a file in an existing folder.")
        except (argparse.ArgumentTypeError, OSError, RuntimeError, ValueError) as error:
            self.show_error("Check the source and output file", error)
            return
        if output.exists() and not messagebox.askyesno(
            "Replace manifest?", f"Replace the existing file {output.name}?", parent=self.root,
        ):
            return

        is_youtube = provider is self.youtube
        output_format = self.youtube_format if is_youtube else LOOP

        def work(operation):
            warnings = []

            def warn(message):
                warnings.append(message)
                operation.log(f"Warning: {message}", detail=True)

            if is_youtube:
                title, videos = read_youtube(self.downloader, identifier, warn, operation)
                content = youtube_loop(videos) if output_format == LOOP else videos
            else:
                title, content = read_archive(identifier, warn, operation)
            operation.check()
            operation.log(f"Writing {len(content):,} videos to {output.name}…")
            operation.log(f"Output file: {output}", detail=True)
            data = loop_manifest(content) if output_format == LOOP else content
            write_json(output, data, before_replace=operation.begin_commit)
            return title, content, warnings

        def completed(result):
            title, content, warnings = result
            self.last_save_folder = output.parent
            try:
                self.write_settings(last_save_folder=str(self.last_save_folder))
            except (OSError, ValueError) as error:
                warnings.insert(0, f"Could not save the folder preference for future sessions. {error}")
            provider.output.set(str(output))
            provider.show_preview(output_format, title, output.name, content[0])
            self.set_status(f"Saved {len(content):,} video(s) to {output.name}.")
            if warnings:
                details = "\n".join(warning[:200] for warning in warnings[:6])
                if len(warnings) > 6:
                    details += f"\nAnd {len(warnings) - 6} more."
                messagebox.showwarning("Manifest saved with warnings", details, parent=self.root)

        self.start_job(work, completed, "Could not generate manifest", provider=provider)

    def start_job(self, work, completed, error_title, *, provider=None):
        self.active_provider = provider
        self.operation = Operation(lambda message, detail: self.progress.put(
            (strftime("%H:%M:%S"), message, detail)))
        self.set_busy(True)
        self.append_log([], reset=True)
        self.set_status("Working…")
        self.job = self.executor.submit(work, self.operation)
        self.completed = completed
        self.root.after(80, self.poll_job, error_title)

    def stop(self):
        if self.operation.stop():
            self.active_provider.save_button.configure(text="Stopping…")
            self.active_provider.save_button.state(["disabled"])
            message = "Stopping… waiting for active requests to finish."
            self.status.set(message)
            self.operation.log(message)

    def poll_job(self, error_title):
        finished = self.job.done()
        lines = []
        try:
            while True:
                stamp, message, detail = self.progress.get_nowait()
                lines.append(f"{stamp}  {message}")
                if not detail and not self.operation.stopping:
                    self.status.set(message)
        except Empty:
            pass
        if lines:
            self.append_log(lines)
        if not finished:
            self.root.after(80, self.poll_job, error_title)
            return
        job, completed, stopped = self.job, self.completed, self.operation.stopping
        self.job = self.completed = None
        self.operation = self.active_provider = None
        self.set_busy(False)
        self.refresh_tool_status()
        try:
            result = job.result()
        except Exception as error:
            if stopped:
                self.set_status("Generation stopped. No manifest was written.")
            else:
                self.show_error(error_title, error)
        else:
            completed(result)

    def set_busy(self, busy):
        for provider in (self.youtube, self.archive):
            provider.set_busy(busy, busy and provider is self.active_provider)
        state = ["disabled"] if busy else ["!disabled"]
        for widget in (self.update_button, self.settings_button, *self.format_buttons):
            widget.state(state)
        if busy:
            self.activity.grid()
            self.activity.start(15)
        else:
            self.activity.stop()
            self.activity.grid_remove()

    def show_error(self, title, error):
        self.status.set(title)
        self.append_log([f"{strftime('%H:%M:%S')}  {title}. {error}"])
        messagebox.showerror(title, str(error), parent=self.root)

    def close(self):
        if self.job is None:
            self.executor.shutdown(wait=False)
            self.root.destroy()
        else:
            messagebox.showinfo(APP_NAME, "Wait for the current operation to finish before closing.", parent=self.root)


def main():
    root = tk.Tk()
    local_app_data = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    Application(root, local_app_data / "PlaylistManifestGenerator")
    root.mainloop()


if __name__ == "__main__":
    main()
