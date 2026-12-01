"""Kairos Local Connector: explicit, read-only folder scan and authenticated upload."""
from __future__ import annotations

import hashlib
import json
import os
import threading
import urllib.error
import urllib.request
from pathlib import Path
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
    def __init__(self):
        self.root = Tk()
        self.root.title("Kairos Local Connector")
        self.root.geometry("690x560")
        self.root.minsize(560, 460)
        self.folder = None
        self.bundle = None
        self.token = StringVar()
        self.url = StringVar(value="https://data-lineage-engine-5i2x.vercel.app")
        self.status = StringVar(value="Choose a folder you are authorized to scan.")
        self._build()

    def _build(self):
        frame = ttk.Frame(self.root, padding=22)
        frame.pack(fill=BOTH, expand=True)
        ttk.Label(frame, text="KAIROS LOCAL CONNECTOR", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        ttk.Label(frame, text="Connect an authorized folder", font=("Segoe UI", 20, "bold")).pack(anchor="w", pady=(8, 4))
        ttk.Label(frame, text="Kairos reads files from the folder you select. It never edits or deletes source files.", wraplength=620).pack(anchor="w", pady=(0, 18))
        ttk.Label(frame, text="Kairos workspace").pack(anchor="w")
        ttk.Entry(frame, textvariable=self.url).pack(fill="x", pady=(4, 12))
        ttk.Label(frame, text="One-time connector key (created in Workspace administration)").pack(anchor="w")
        ttk.Entry(frame, textvariable=self.token, show="•").pack(fill="x", pady=(4, 12))
        controls = ttk.Frame(frame)
        controls.pack(fill="x")
        ttk.Button(controls, text="Choose folder", command=self.choose_folder).pack(side=LEFT)
        ttk.Button(controls, text="Scan folder", command=self.scan).pack(side=LEFT, padx=8)
        ttk.Button(controls, text="Import selected folder", command=self.import_folder).pack(side=RIGHT)
        self.tree = ttk.Treeview(frame, columns=("kind", "bytes"), show="tree headings", height=13)
        self.tree.heading("#0", text="Relative file path")
        self.tree.heading("kind", text="Type")
        self.tree.heading("bytes", text="Size")
        self.tree.column("kind", width=100)
        self.tree.column("bytes", width=100, anchor="e")
        self.tree.pack(fill=BOTH, expand=True, pady=14)
        ttk.Label(frame, textvariable=self.status, wraplength=620).pack(anchor="w")
        ttk.Label(frame, text="Only file metadata and supported text artifacts are sent after you select Import. Binary contents stay on this computer.", wraplength=620).pack(anchor="w", pady=(10, 0))

    def choose_folder(self):
        selected = filedialog.askdirectory(title="Select a repository folder (read-only)")
        if selected:
            self.folder = Path(selected)
            self.bundle = None
            self.status.set(f"Selected {self.folder.name}. Choose Scan folder to inspect it locally.")

    def scan(self):
        if not self.folder:
            messagebox.showinfo("Choose a folder", "Select the repository folder first.")
            return
        try:
            self.bundle = scan_folder(self.folder)
            self.tree.delete(*self.tree.get_children())
            for item in self.bundle["files"]:
                self.tree.insert("", END, text=item["path"], values=(Path(item["path"]).suffix.upper().lstrip(".") or "FILE", f"{item['size_bytes']:,} B"))
            self.status.set(f"Scan complete: {len(self.bundle['files'])} files. Nothing has been sent yet.")
        except Exception as exc:
            self.bundle = None
            messagebox.showerror("Scan failed", str(exc))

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
        threading.Thread(target=self._send, args=(token,), daemon=True).start()

    def _send(self, token):
        try:
            preview, commit = _perform_import(self.url.get().strip(), token, self.folder.name, self.bundle)
            summary = commit.get("summary", {})
            self.root.after(0, self.status.set, f"Imported {len(self.bundle['files'])} files: {summary.get('persisted_assets', preview.get('preview', {}).get('assets', 0))} assets and {summary.get('persisted_relationships', 0)} declared dependencies.")
        except Exception as exc:
            self.root.after(0, self.status.set, f"Import failed: {exc}")

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    ConnectorWindow().run()
