"""Kairos Local Connector: explicit, read-only folder scan and authenticated upload."""
from __future__ import annotations

import hashlib
import json
import os
import threading
import urllib.error
import urllib.request
from pathlib import Path
import tkinter as tk
from tkinter import BOTH, END, LEFT, RIGHT, StringVar, Tk, filedialog, messagebox
from tkinter import ttk

MAX_FILES = 500
MAX_FILE_BYTES = 512 * 1024
MAX_REQUEST_BYTES = 3_500_000
IGNORED_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".next", "target"}


def scan_folder(root: str | Path) -> dict:
    """Build the same relative-path bundle accepted by Kairos folder ingestion.

    The scanner never changes source files. Binary files contribute inventory
    metadata only; readable text artifacts are sent only after the user clicks
    the explicit Import button.
    """
    root = Path(root).resolve(strict=True)
    entries = []
    for directory, names, filenames in os.walk(root, followlinks=False):
        names[:] = sorted(n for n in names if n.casefold() not in IGNORED_DIRS)
        for filename in sorted(filenames):
            path = Path(directory) / filename
            if path.is_symlink() or not path.is_file():
                continue
            relative = path.relative_to(root).as_posix()
            size = path.stat().st_size
            if size > MAX_FILE_BYTES:
                raise ValueError(f"{relative} is larger than 512 KiB; this connector demo caps file size.")
            raw = path.read_bytes()
            try:
                text = raw.decode("utf-8-sig")
                binary = False
            except UnicodeDecodeError:
                text = ""
                binary = True
            entries.append({
                "path": relative,
                "content": text,
                "binary": binary,
                "size_bytes": size,
                "sha256": hashlib.sha256(raw).hexdigest(),
            })
            if len(entries) > MAX_FILES:
                raise ValueError(f"Folder has more than {MAX_FILES} files; select a smaller repository.")
    if not entries:
        raise ValueError("No files were found in the selected folder.")
    bundle = {"files": entries}
    encoded_size = len(json.dumps(bundle, separators=(",", ":")).encode("utf-8"))
    if encoded_size > MAX_REQUEST_BYTES:
        raise ValueError("The folder bundle is larger than the 3.5 MB demo upload limit.")
    return bundle


def kairos_request(base_url: str, token: str, path: str, body: dict) -> dict:
    url = base_url.rstrip("/") + path
    request = urllib.request.Request(
        url,
        data=json.dumps(body, separators=(",", ":")).encode("utf-8"),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:1000]
        raise RuntimeError(f"Kairos returned HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Kairos could not be reached: {exc.reason}") from exc
    return result


def _perform_import(base_url: str, token: str, folder_name: str, content: dict) -> tuple[dict, dict]:
    common = {"kind": "folder_bundle", "filename": folder_name, "content": content}
    preview = kairos_request(base_url, token, "/api/v1/ingest/preview", common)
    if not preview.get("ok") or not preview.get("commit_ready"):
        raise RuntimeError(preview.get("commit_blocker") or "Kairos did not approve this folder preview.")
    commit = kairos_request(
        base_url,
        token,
        "/api/v1/ingest/commit",
        {**common, "idempotency_key": "local-connector:" + hashlib.sha256(
            json.dumps(content, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()},
    )
    if not commit.get("ok"):
        raise RuntimeError("Kairos did not confirm the folder import.")
    return preview, commit


class ConnectorWindow:
    COLORS = {
        "bg": "#F3F4F6", "surface": "#FFFFFF", "ink": "#0B0B0C",
        "muted": "#5F6368", "line": "#DADCE0", "blue": "#4285F4",
        "blue_tint": "#E8F0FE", "yellow": "#FBBC04", "green": "#34A853",
        "green_tint": "#E3F4E8", "red_tint": "#FDECEA", "code": "#ECEEF1",
    }

    def __init__(self):
        self.root = Tk()
        self.root.title("Kairos Local Connector")
        self.root.geometry("980x740")
        self.root.minsize(760, 620)
        self.root.configure(background=self.COLORS["bg"])
        self.folder = None
        self.bundle = None
        self.token = StringVar()
        self.url = StringVar(value="https://data-lineage-engine-5i2x.vercel.app")
        self.status = StringVar(value="Choose a folder you are authorized to scan.")
        self.folder_label = StringVar(value="No folder selected")
        self.file_count = StringVar(value="0 FILES")
        self.workflow = StringVar(value="1  CONNECT FOLDER")
        self.busy = False
        self._configure_styles()
        self._build()

    def _configure_styles(self):
        c = self.COLORS
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("TFrame", background=c["bg"])
        style.configure("TLabel", background=c["bg"], foreground=c["ink"], font=("Segoe UI", 10))
        style.configure("Eyebrow.TLabel", background=c["blue_tint"], font=("Consolas", 9, "bold"), foreground=c["muted"])
        style.configure("HeroTitle.TLabel", background=c["blue_tint"], font=("Segoe UI", 22, "bold"), foreground=c["ink"])
        style.configure("HeroCopy.TLabel", background=c["blue_tint"], font=("Segoe UI", 10), foreground=c["muted"])
        style.configure("Field.TLabel", background=c["surface"], font=("Consolas", 9, "bold"), foreground=c["muted"])
        style.configure("TEntry", fieldbackground=c["surface"], foreground=c["ink"], insertcolor=c["ink"],
                        bordercolor=c["ink"], lightcolor=c["ink"], darkcolor=c["ink"], borderwidth=2, padding=(10, 8))
        style.map("TEntry", bordercolor=[("focus", c["blue"])], lightcolor=[("focus", c["blue"])])
        style.configure("TButton", font=("Segoe UI", 10, "bold"), padding=(14, 10), background=c["surface"],
                        foreground=c["ink"], bordercolor=c["ink"], lightcolor=c["ink"], darkcolor=c["ink"], borderwidth=2)
        style.map("TButton", background=[("active", c["blue_tint"]), ("disabled", c["code"])],
                  foreground=[("disabled", c["muted"])])
        style.configure("Primary.TButton", background=c["yellow"], foreground=c["ink"],
                        font=("Segoe UI", 10, "bold"), padding=(16, 10), borderwidth=2)
        style.map("Primary.TButton", background=[("active", "#FFD54F"), ("disabled", c["code"])])
        style.configure("Treeview", background=c["surface"], fieldbackground=c["surface"], foreground=c["ink"],
                        font=("Segoe UI", 10), rowheight=32, bordercolor=c["ink"], borderwidth=1)
        style.map("Treeview", background=[("selected", c["blue_tint"])], foreground=[("selected", c["ink"])])
        style.configure("Treeview.Heading", background=c["code"], foreground=c["ink"],
                        font=("Consolas", 9, "bold"), padding=(10, 9), bordercolor=c["ink"], borderwidth=1)
        style.map("Treeview.Heading", background=[("active", c["blue_tint"])])
        style.configure("Vertical.TScrollbar", background=c["code"], troughcolor=c["bg"],
                        bordercolor=c["ink"], arrowcolor=c["ink"])

    def _build(self):
        c = self.COLORS
        outer = tk.Frame(self.root, background=c["bg"], padx=30, pady=24)
        outer.pack(fill=BOTH, expand=True)
        outer.grid_columnconfigure(0, weight=1)
        outer.grid_rowconfigure(4, weight=1)

        top = tk.Frame(outer, background=c["bg"])
        top.grid(row=0, column=0, sticky="ew", pady=(0, 18))
        tk.Label(top, text="K", width=2, background=c["yellow"], foreground=c["ink"],
                 font=("Segoe UI", 15, "bold"), relief="solid", borderwidth=2, padx=5, pady=3).pack(side=LEFT, padx=(0, 11))
        brand = tk.Frame(top, background=c["bg"])
        brand.pack(side=LEFT, anchor="w")
        tk.Label(brand, text="KAIROS", background=c["bg"], foreground=c["ink"], font=("Segoe UI", 13, "bold")).pack(anchor="w")
        tk.Label(brand, text="METADATA PLATFORM", background=c["bg"], foreground=c["muted"], font=("Consolas", 8)).pack(anchor="w")
        tk.Label(top, text="LOCAL CONNECTOR  ·  READ ONLY", background=c["green_tint"], foreground=c["ink"],
                 font=("Consolas", 9, "bold"), padx=12, pady=8, relief="solid", borderwidth=2).pack(side=RIGHT)

        flow = tk.Frame(outer, background=c["surface"], padx=16, pady=11,
                        highlightbackground=c["line"], highlightthickness=1)
        flow.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        tk.Label(flow, textvariable=self.workflow, background=c["surface"], foreground=c["blue"],
                 font=("Segoe UI", 10, "bold")).pack(side=LEFT)
        tk.Label(flow, text="Choose a folder  →  Review files  →  Import to Kairos", background=c["surface"],
                 foreground=c["muted"], font=("Segoe UI", 9)).pack(side=RIGHT)

        shadow = tk.Frame(outer, background=c["ink"])
        shadow.grid(row=2, column=0, sticky="ew", pady=(0, 14))
        hero = tk.Frame(shadow, background=c["blue_tint"], padx=24, pady=18,
                        highlightbackground=c["ink"], highlightthickness=2)
        hero.pack(fill="both", expand=True, padx=(0, 4), pady=(0, 4))
        ttk.Label(hero, text="CONNECT YOUR FILE REPOSITORY", style="Eyebrow.TLabel").pack(anchor="w")
        ttk.Label(hero, text="Scan an authorized folder", style="HeroTitle.TLabel").pack(anchor="w", pady=(7, 2))
        ttk.Label(hero, text="Kairos reads only the folder you choose. Your original files are never changed or deleted.",
                  style="HeroCopy.TLabel", wraplength=850).pack(anchor="w")

        access = tk.Frame(outer, background=c["surface"], padx=20, pady=16,
                          highlightbackground=c["ink"], highlightthickness=2)
        access.grid(row=3, column=0, sticky="ew", pady=(0, 14))
        access.grid_columnconfigure(0, weight=1)
        ttk.Label(access, text="KAIROS WORKSPACE", style="Field.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Entry(access, textvariable=self.url).grid(row=1, column=0, sticky="ew", pady=(5, 13))
        ttk.Label(access, text="INGEST-ONLY CONNECTOR KEY", style="Field.TLabel").grid(row=2, column=0, sticky="w")
        ttk.Entry(access, textvariable=self.token, show="•").grid(row=3, column=0, sticky="ew", pady=(5, 0))

        repository = tk.Frame(outer, background=c["surface"], padx=18, pady=14,
                              highlightbackground=c["ink"], highlightthickness=2)
        repository.grid(row=4, column=0, sticky="nsew", pady=(0, 12))
        repository.grid_columnconfigure(0, weight=1)
        repository.grid_rowconfigure(2, weight=1)
        repo_head = tk.Frame(repository, background=c["surface"])
        repo_head.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        tk.Label(repo_head, text="SELECTED REPOSITORY", background=c["surface"], foreground=c["muted"],
                 font=("Consolas", 9, "bold")).pack(side=LEFT)
        tk.Label(repo_head, textvariable=self.file_count, background=c["yellow"], foreground=c["ink"],
                 font=("Consolas", 9, "bold"), padx=10, pady=4, relief="solid", borderwidth=1).pack(side=RIGHT)
        tk.Label(repository, textvariable=self.folder_label, background=c["surface"], foreground=c["ink"],
                 font=("Segoe UI", 11, "bold"), anchor="w").grid(row=1, column=0, sticky="ew", pady=(0, 10))

        table = tk.Frame(repository, background=c["surface"])
        table.grid(row=2, column=0, sticky="nsew")
        table.grid_columnconfigure(0, weight=1)
        table.grid_rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(table, columns=("path", "kind", "bytes"), show="headings", height=8)
        self.tree.heading("path", text="FILE", anchor="w")
        self.tree.heading("kind", text="TYPE", anchor="w")
        self.tree.heading("bytes", text="SIZE", anchor="e")
        self.tree.column("path", minwidth=220, width=520, stretch=True)
        self.tree.column("kind", minwidth=80, width=120, stretch=False)
        self.tree.column("bytes", minwidth=90, width=120, anchor="e", stretch=False)
        scrollbar = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")

        controls = tk.Frame(outer, background=c["bg"])
        controls.grid(row=5, column=0, sticky="ew", pady=(0, 10))
        self.choose_button = ttk.Button(controls, text="Choose folder", command=self.choose_folder)
        self.choose_button.pack(side=LEFT)
        self.scan_button = ttk.Button(controls, text="Scan folder", command=self.scan, state="disabled")
        self.scan_button.pack(side=LEFT, padx=(9, 0))
        self.import_button = ttk.Button(controls, text="Import folder", style="Primary.TButton", command=self.import_folder, state="disabled")
        self.import_button.pack(side=RIGHT)
        self.progress = ttk.Progressbar(outer, mode="indeterminate")
        self.progress.grid(row=6, column=0, sticky="ew", pady=(0, 8))

        status = tk.Frame(outer, background=c["blue_tint"], padx=12, pady=9,
                          highlightbackground=c["ink"], highlightthickness=1)
        status.grid(row=7, column=0, sticky="ew")
        tk.Label(status, textvariable=self.status, background=c["blue_tint"], foreground=c["ink"],
                 font=("Segoe UI", 9), anchor="w", justify="left", wraplength=850).pack(fill="x")
        tk.Label(outer, text="Preview stays local · Import sends one confirmed batch · Binary contents stay on this device",
                 background=c["bg"], foreground=c["muted"], font=("Consolas", 8)).grid(row=8, column=0, sticky="w", pady=(9, 0))

    def choose_folder(self):
        selected = filedialog.askdirectory(title="Select a repository folder (read-only)")
        if selected:
            self.folder = Path(selected)
            self.bundle = None
            self.folder_label.set(str(self.folder))
            self.file_count.set("READY TO SCAN")
            self.workflow.set("2  FOLDER SELECTED  ·  NEXT: SCAN AND REVIEW")
            self.tree.delete(*self.tree.get_children())
            self.scan_button.configure(state="normal")
            self.import_button.configure(state="disabled")
            self.status.set(f"Selected {self.folder.name}. Choose Scan folder to inspect it locally.")

    def scan(self):
        if not self.folder:
            messagebox.showinfo("Choose a folder", "Select the repository folder first.")
            return
        try:
            self.scan_button.configure(state="disabled", text="Scanning…")
            self.workflow.set("SCANNING FOLDER  ·  PREVIEW STAYS ON THIS DEVICE")
            self.root.update_idletasks()
            self.bundle = scan_folder(self.folder)
            self.tree.delete(*self.tree.get_children())
            for item in self.bundle["files"]:
                self.tree.insert("", END, values=(item["path"], Path(item["path"]).suffix.upper().lstrip(".") or "FILE", f"{item['size_bytes']:,} B"))
            self.file_count.set(f"{len(self.bundle['files'])} FILES")
            self.workflow.set(f"3  REVIEW {len(self.bundle['files'])} FILES  ·  READY TO IMPORT")
            self.status.set(f"Scan complete: {len(self.bundle['files'])} files. Nothing has been sent yet.")
            self.import_button.configure(state="normal")
        except Exception as exc:
            self.bundle = None
            self.file_count.set("SCAN FAILED")
            self.workflow.set("SCAN FAILED  ·  CHOOSE OR CHECK THE FOLDER")
            messagebox.showerror("Scan failed", str(exc))
        finally:
            self.scan_button.configure(state="normal" if self.folder else "disabled", text="Scan again")

    def import_folder(self):
        if not self.bundle or not self.folder:
            messagebox.showinfo("Scan first", "Choose a folder and scan it before importing.")
            return
        token = self.token.get().strip()
        if not token.startswith("kairos_sk_"):
            messagebox.showerror("Connector key required", "Create an ingest-only key in Kairos Workspace administration, then paste it here.")
            return
        if not messagebox.askyesno("Confirm folder import", f"Send metadata for {len(self.bundle['files'])} files in {self.folder.name} to Kairos?"):
            return
        self.status.set("Previewing and importing the selected folder…")
        self.busy = True
        self.workflow.set("IMPORTING  ·  SENDING ONE CONFIRMED BATCH")
        self.import_button.configure(state="disabled", text="Importing…")
        self.choose_button.configure(state="disabled")
        self.progress.start(12)
        threading.Thread(target=self._send, args=(token,), daemon=True).start()

    def _send(self, token):
        try:
            preview, commit = _perform_import(self.url.get().strip(), token, self.folder.name, self.bundle)
            summary = commit.get("summary", {})
            self.root.after(0, self._finish_import, True, f"Import complete · {len(self.bundle['files'])} files · {summary.get('persisted_assets', preview.get('preview', {}).get('assets', 0))} assets · {summary.get('persisted_relationships', 0)} declared dependencies")
        except Exception as exc:
            self.root.after(0, self._finish_import, False, f"Import failed: {exc}")

    def _finish_import(self, success, message):
        self.progress.stop()
        self.busy = False
        self.status.set(message)
        self.workflow.set("IMPORT COMPLETE  ·  BATCH RECORDED IN KAIROS" if success else "IMPORT NEEDS ATTENTION  ·  RETRY WHEN READY")
        self.import_button.configure(state="normal" if self.bundle else "disabled", text="Import folder")
        self.choose_button.configure(state="normal")

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    ConnectorWindow().run()
