# Kairos Local Connector

The Windows companion application scans only the folder the user selects. It
does not modify source files. A full relative-path inventory is previewed
locally, and the user must confirm before the connector sends a single
authenticated `folder_bundle` request to Kairos.

## Demo setup

1. In Kairos, open **Workspace administration → API keys** and create an
   **Ingest selected files only** key. Copy it once. This key can only call
   `/api/v1/ingest/preview` and `/api/v1/ingest/commit`; it cannot read catalog
   data, manage the workspace, or access other API routes.
2. Install and open **Kairos Local Connector**.
3. Paste the key, choose the Kairos workspace URL, and select a folder.
4. Click **Scan folder** to inspect the file list locally.
5. Click **Import selected folder** and confirm. Kairos previews the combined
   bundle first, then commits it atomically. Declared relationships come only
   from supported artifacts such as dbt manifests and SQL; folder containment
   is inventory organization, not lineage evidence.
6. Revoke the key in Workspace administration when the connector is no longer
   needed.

The connector sends UTF-8 text for supported metadata artifacts, plus relative
paths, sizes, modification independent SHA-256 checksums, and binary flags.
Binary contents stay on the computer. The current demo caps a folder at 500
files, 512 KiB per file, and 3.5 MB per request. CSV, SQL, JSON, dbt manifest,
dbt run-results, and metadata-graph files use the existing Kairos import
adapters. Other files are registered as generic inventory assets. It does not
read full PDF/DOCX/XLSX contents or infer relationships from names.

## Build the Windows executable

The repository includes `KairosConnector.spec` and an Inno Setup recipe. On a
Windows build machine with Python 3.12, install the build dependency and run
the included `build_windows.ps1`. This creates a single-file executable and,
when Inno Setup is installed, a familiar `KairosConnectorSetup.exe` installer.
Do not distribute a build until it has been signed with the organization's
code-signing certificate.

The source is deliberately small and uses Python's standard library only.
The UI never logs or saves the ingest key; close the app and its process memory
releases it. Rotate/revoke the key if the computer is shared or compromised.
