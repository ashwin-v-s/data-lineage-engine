# Kairos Demo 1 and Demo 3 — Verified Presentation Runbook

**Verified:** 2026-12-02  
**Production app:** <https://data-lineage-engine-5i2x.vercel.app>  
**Audience:** product demo / project evaluation  
**Purpose:** exact click path and narration for Demo 1 (authentication and workspace isolation) and Demo 3 (folder and file ingestion).

> **Demo story:** Demo 1 shows who can access a Kairos workspace. Demo 3 shows how an authenticated user imports existing metadata files into that workspace and explores the resulting catalog. Demo 3 does not show dbt generating those files or prove that a pipeline executed.

## Verified results

| Check | Result |
|---|---|
| Production health endpoint | `GET /healthz` returned HTTP 200. |
| Production auth configuration | `GET /api/v1/auth/config` returned HTTP 200. |
| Catalog without sign-in | Returned HTTP 401. |
| Demo account sign-in | Supabase issued a session; Kairos workspace endpoints returned HTTP 200. Credentials and token were not printed. |
| Demo account workspace list | One workspace returned. This account does not demonstrate switching between two workspaces in the UI. |
| Live RLS check | All 51 checked workspace-scoped tables passed. The app role cannot bypass RLS. |
| Live workspace-isolation check | Cross-workspace reads/writes were blocked; the owner workspace could read its own test asset. Test rows were rolled back. |
| Ingestion prerequisites | Production migrations `0021_dataset_source_metadata.sql` and `0022_ingest_only_connector_keys.sql` were applied after the check found `source_metadata` missing. The actual import commit then passed. |
| Fixture parser check | All five supported fixture formats passed in both fixture directories. |
| Authenticated production preview: metadata graph | 9 assets, 9 relationships, 41 columns; preview wrote no records. |
| Authenticated production preview: whole `docs/demo-fixtures` folder | All 10 files accepted together: 32 assets, 49 declared relationships, 66 columns, 6 warnings; preview wrote no records. |
| Authenticated production import: whole folder | Commit succeeded with warnings: 32 persisted assets and 49 declared relationships. The records are synthetic demo fixtures. |
| Same-key retry | Returned `replayed: true` and the same import ID. |
| Catalog readback | 28 assets and 231 edges returned in the current workspace page; the `fct_daily_revenue` model was present with 6 columns and declared domain `Finance & Revenue`. Existing catalog records are included in those totals. |
| Backend tests | 77 passed. Workspace/membership tests: 32 passed, 2 skipped. |
| Frontend unit tests | 158 passed across 14 files. |
| Frontend browser smoke tests | 7 passed, 1 skipped. This suite exercises the app shell and asset removal, not the full authenticated folder picker. |

The older Demo 3 guide has fixture counts that differ from the current parser. Use the live preview counts above when presenting this checkout. The 6 folder warnings were expected: some files have no declared relationships, and the CSV adapter reads headers only. They are warnings, not failed imports.

## Before the presentation

1. Open the production app in Edge or Chrome: <https://data-lineage-engine-5i2x.vercel.app>.
2. Confirm the demo account can sign in. Keep credentials, access tokens, and `.env` off screen.
3. Use the demo account’s existing workspace. The configured account currently returns one workspace, so don’t promise a live workspace-switching comparison.
4. The successful whole-folder rehearsal import has already been written to that workspace. You can show the existing assets immediately, or repeat the folder preview/import to demonstrate the buttons. Re-importing may add an import-history record; the catalog assets are reconciled by identity.
5. Folder picker requires a browser with the File System Access API. Use HTTPS in Edge or Chrome. Select only `E:\EDI-Metadata_Lineage\docs\demo-fixtures` for this scripted demo.

## Demo 1 — Sign-in, workspace isolation, and profile

**Target time:** 8–10 minutes.

### 1. Show the signed-out state

Open the production URL in a signed-out browser window. Show the Kairos sign-in page.

**Say:**

> “I’m starting signed out. Kairos requires a user session before it will return workspace catalog data. Signing in establishes the user identity; workspace membership determines which workspace they may use.”

### 2. Sign in

Enter the demo account credentials in the sign-in form. Do not reveal the password or browser storage. Wait for the authenticated dashboard and user profile to appear.

**Say:**

> “The identity provider authenticates the user. Kairos then uses that verified identity when it handles workspace requests.”

### 3. Show the active workspace

Open the workspace selector or **Workspace Administration** from the navigation. Show the active workspace name and the membership/role area if it is available to this account.

**Say:**

> “The workspace is the boundary around the catalog. A member’s role controls which workspace actions they can perform.”

The configured demo account returns **one** workspace. You can show its identity and administration screen, but you cannot show a real switch to a second workspace with this account alone.

### 4. Prove the API also requires authentication

Open a separate InPrivate window with no Kairos session and visit:

```text
https://data-lineage-engine-5i2x.vercel.app/api/v1/catalog
```

Show the `401` response. Return to the signed-in window.

**Say:**

> “The server checks the API request too. Protecting only the page would not protect the data if someone could call the API directly.”

### 5. Explain and, if useful, run the isolation check

The following read/write isolation verification passed against the configured database. It creates temporary test rows and rolls them back:

```powershell
$env:PYTHONPATH='.'
python scripts/db/verify_workspace_isolation.py
```

Expected output:

```text
PASS: kairos_app cannot read, insert into, or update another workspace.
PASS: the owning workspace can read its own test dataset.
PASS: temporary workspaces and datasets were rolled back.
```

For the broader policy check:

```powershell
$env:PYTHONPATH='.'
python scripts/db/verify_rls.py
```

Expected summary: `51/51 tables passed, 0 failed`.

**Say:**

> “The database enforces the workspace boundary as well as the application. The isolation check attempts cross-workspace access and confirms that the other workspace’s rows are not readable or writable.”

### 6. Close Demo 1

**Say:**

> “That establishes the identity and workspace context. I’ll use this signed-in workspace in Demo 3 to import metadata and inspect the resulting catalog.”

### Demo 1 questions

**“Can this user see another company’s catalog?”**  
“Only if they are an authorized member of that workspace. The server validates membership, and database row-level security enforces the workspace scope.”

**“Did we demonstrate switching between two users?”**  
“Not in this run. The configured account has one workspace. The database isolation verification is the evidence for cross-workspace enforcement; a second account is needed to show the two-user UI comparison.”

## Demo 3 — Local folder and file ingestion

**Target time:** 8–12 minutes.

### What the demo folder contains

Select this folder in the browser picker:

```text
E:\EDI-Metadata_Lineage\docs\demo-fixtures
```

It currently contains 10 files, including metadata graph JSON, dbt manifest JSON, SQL, CSV, inventory JSON, and README/other JSON fixtures. The ingestion screen scans the selected folder and sends supported text files together as one `folder_bundle` batch.

### 1. Open the ingestion page

From the authenticated Kairos dashboard, click **Import metadata** or **Connect / import metadata**. The page is `/ingestion.html`.

Point out the **Import a local folder** section and its buttons:

- **Choose a folder**
- **Preview selected file**
- **Preview entire folder**
- **Ingest entire folder**

**Say:**

> “I can choose a whole project folder. Kairos reads the folder selected through the browser permission prompt; I don’t need to pick every file one at a time.”

### 2. Select and scan the fixture folder

Click **Choose a folder**, approve the browser prompt, and select `docs\demo-fixtures`. Wait for the file tree and status to finish scanning.

The browser should report that it scanned **10 files**. It should list their relative paths, formats, and sizes.

**Say:**

> “The files are listed locally first. At this point, the scan has not uploaded the folder contents. I can inspect a file before I decide to send anything.”

If the picker opens at a different location, navigate to the workspace path above. Do not select the entire `E:\` drive or a folder containing `.env`, credentials, or unrelated business data.

### 3. Demonstrate local file preview

Click `enterprise_metadata_graph.json` in the list, then click **Preview selected file**. Show the preview content and file details.

**Say:**

> “This selected-file preview is local in the browser. The content remains on this computer until I choose an action that sends it to the authenticated Kairos API.”

The local preview should not make an ingestion API request. The folder preview in the next step is different: it sends the selected folder’s text contents to the server for validation, but does not commit them to the database.

### 4. Preview the entire folder as one batch

Click **Preview entire folder**. Wait for the server validation result.

For the current 10-file fixture directory, the verified production result was:

```text
10 files
32 assets
49 declared relationships
66 columns
6 warnings
```

The warnings explain that some artifacts do not declare relationships and that CSV import reads the header only. Preview is non-persisting.

**Say:**

> “This is one combined folder preview. Kairos validates the supported files together and reports what it found before writing anything. The warnings are about files that don’t contain lineage declarations or row data; Kairos does not invent those relationships.”

### 5. Import the entire folder

Click **Ingest entire folder**. Keep the page open while the authenticated API commits the batch. The verified production result was:

```text
Import status: COMMITTED_WITH_WARNINGS
Persisted assets: 32
Persisted declared relationships: 49
```

The import used one folder-bundle commit. The test re-sent the same idempotency key and got `replayed: true` with the same import ID, confirming retry protection.

**Say:**

> “Now I’m confirming the whole folder. Kairos commits this batch together to the signed-in workspace. If the same request is retried with the same idempotency key, Kairos returns the original import instead of writing it again.”

Allow a minute or two for the hosted commit if the service is cold. Don’t click the import button repeatedly while it is saving.

### 6. Inspect what Kairos stored

After the success message, refresh the metadata store/catalog. Search for or open `fct_daily_revenue`, `stg_orders_enriched`, or `enterprise_metadata_graph.json`. Then open **Lineage → Visual explorer** and inspect a declared relationship.

The production catalog readback after the rehearsal import included `fct_daily_revenue` in schema `analytics`, with six columns and the declared domain `Finance & Revenue`.

**Say:**

> “The catalog now contains the metadata from these files. The graph shows relationships that the artifacts declared. This import alone does not prove that a pipeline ran or that data physically moved during a run.”

### 7. Explain each file type accurately

- **dbt manifest:** dbt resources, descriptions, columns, and declared dependencies.
- **SQL:** dependencies the parser can identify from SQL statements. This is static evidence; Kairos does not execute the SQL here.
- **Metadata graph JSON:** explicitly supplied assets and relationships.
- **CSV:** header/schema information only; the importer does not ingest its data rows.
- **Inventory JSON:** file paths and directory membership, not data-flow lineage.
- **Other supported text files:** may be recorded as file assets; they only contribute relationships if they explicitly describe them in a supported format.

**Say:**

> “Different artifacts provide different evidence. A manifest describes a project; SQL describes dependencies in code; runtime events are needed to show what an executed run actually touched.”

### 8. Close Demo 3

**Say:**

> “Demo 3 proved that a user can select a folder, preview all its files together, and import the supported metadata into the workspace. The files were already present in the folder. Showing Kairos generate artifacts by running dbt is a separate Airflow/dbt demo.”

## What not to claim

- Don’t say that importing a manifest or SQL file proves that a pipeline ran.
- Don’t call a dbt-declared owner a verified Kairos user assignment.
- Don’t call declared/static dependencies runtime-observed lineage.
- Don’t say the CSV data rows were imported; the CSV adapter reads its header only.
- Don’t say Demo 1 showed two-workspace switching; the configured account currently has one workspace.

## Troubleshooting on demo day

| Symptom | What to check |
|---|---|
| Sign-in does not complete | Confirm the demo account is enabled and the browser can reach the Supabase auth service. Keep tokens and passwords private. |
| Catalog says sign-in is required | Reauthenticate, reload the dashboard, and confirm the correct workspace is active. |
| Browser does not offer folder selection | Use current Edge or Chrome over HTTPS. The single-file selector is the fallback. |
| Folder preview fails | Confirm the selected folder is `docs\demo-fixtures`, all selected files are text, and the folder/request stays within the UI’s limits. The UI reports failures before commit. |
| Preview passes but commit is blocked | The live database was missing migrations 0021 and 0022 during testing; both are now applied. If this message returns, stop and check the deployed database schema before retrying. |
| Import shows warnings | Show the warning text. The tested fixture warnings are expected for files without relationships and CSV header-only ingestion. |

## Test record and limits

Tests and checks run for this runbook:

```text
Fixture verifier: both fixture folders passed all 5 supported fixture checks.
Ingestion/parser suite: 77 passed.
Workspace/membership suite: 32 passed, 2 skipped.
Frontend unit suite: 158 passed in 14 files.
Playwright smoke suite: 7 passed, 1 skipped.
Live migration presence check: passed for all tracked objects.
Live RLS check: 51/51 passed.
Live workspace isolation: passed; temporary test rows rolled back.
Live authenticated account: sign-in and workspace endpoints passed.
Live authenticated folder preview: 10 files, 32 assets, 49 relationships, 66 columns.
Live folder commit: passed; 32 persisted assets and 49 relationships.
Live idempotent replay: passed; same import ID returned.
```

The Playwright suite is a shell/asset-removal smoke suite; it is not a full automated sign-in and file-picker test. I submitted the real sign-in form in a production browser and confirmed the authenticated dashboard and ingestion screen loaded. The browser's native folder permission picker was not automated in headless mode, so the final click-through of that chooser still needs a human in Edge or Chrome. The exact 10 local fixture files were nevertheless sent through the authenticated production folder-preview and commit endpoints, and both passed. Docker/dbt runtime execution is outside Demo 1 and Demo 3 and was not part of these checks.
