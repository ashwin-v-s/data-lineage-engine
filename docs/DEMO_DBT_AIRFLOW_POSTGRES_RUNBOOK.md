# Live demo: PostgreSQL → Airflow → dbt → Kairos

This walkthrough shows the real local Docker pipeline and what each screen proves. It uses synthetic customer, order, and payment data in a local PostgreSQL warehouse. The Airflow metadata database is a separate PostgreSQL container. The signed OpenLineage sender and the dashboard's artifact import are two distinct paths into Kairos.

## The story to tell

> “We start with an authorized connection to our demo data environment. Airflow runs the pipeline. Its first task adds one synthetic order and payment batch to PostgreSQL. dbt reads those source tables, builds staging and analytics tables, runs data tests, and writes a manifest and run-results file. Airflow then publishes signed OpenLineage events to Kairos. The dashboard also imports the generated dbt files through the authenticated preview-and-commit flow. Kairos can therefore show both what the project declares and what this particular execution actually observed.”

Explain the roles in plain language:

| Component | What it does in this demo | What to show |
| --- | --- | --- |
| Docker Compose | Starts five local containers and connects them on a private Compose network. | `docker compose ps` |
| Warehouse PostgreSQL | Stores synthetic source records and dbt output tables. | `raw_enterprise` and `analytics` queries below |
| Airflow metadata PostgreSQL | Stores Airflow DAG, task, schedule, and run state. It is not the business warehouse. | Airflow UI, or the task-state query below |
| Airflow | Orchestrates the ordered tasks: ingest a new demo batch → run dbt → publish OpenLineage. | DAG graph and the three task instances |
| dbt Core | Executes SQL models and data tests; creates `manifest.json` and `run_results.json`. | dbt task log and the generated files |
| OpenLineage | Carries job/run and dataset input/output events from execution to Kairos. | Publisher task log and Kairos Pipeline Runs / Lineage |
| Kairos | Authenticates the signed events, stores runtime records/evidence, and accepts declared metadata from the generated dbt artifacts. | Pipeline Runs, Assets, and Visual explorer |

## Before the demo

1. Start Docker Desktop / Docker Engine. The host running the dashboard must also run the local connector service:

   ```powershell
   cd E:\EDI-Metadata_Lineage\demo-authenticated-ingestion\runtime
   python runner.py
   ```

   Keep this terminal open. The runner listens at `http://127.0.0.1:8792`; it is the local bridge that lets the hosted dashboard ask Docker on this computer to run the pipeline. It does not replace Airflow or dbt.

2. Open Kairos and sign in. Use the live catalog / PostgreSQL data mode. Do not display `.env` or copy its passwords or webhook key into the presentation.

3. Optional readiness check in a second PowerShell window:

   ```powershell
   Invoke-RestMethod http://127.0.0.1:8792/health
   docker compose ps
   ```

   Expected services: `warehouse`, `airflow-db`, `airflow-init`, `airflow-scheduler`, `airflow-webserver`. The two Postgres containers are separate on purpose.

## Live presentation sequence

### 1. Start with the real pipeline action

1. In Kairos, open **Lineage → Pipeline runs**.
2. Select **Run demo (dbt + Airflow)**. This is the live path; **Load sample run** only creates one synthetic event and does not run Docker, Postgres, Airflow, or dbt.
3. Say: “Kairos is asking the local connector to start the Docker pipeline. Airflow is the orchestrator; dbt is the transformation runner.”
4. Wait for the completion message. The local runner waits for all Airflow tasks and rejects stale dbt artifacts. The button then fetches `manifest.json` and `run_results.json`, sends them to authenticated preview, then commits them as a `folder_bundle` with an idempotency key derived from dbt's invocation ID. Airflow independently sends the HMAC-signed OpenLineage events to the configured Kairos workspace.

The browser import and the signed event delivery have different jobs:

- The **manifest** describes the project: resources, dependencies, configs, and declared metadata.
- **run_results** says which dbt resources actually ran and their statuses.
- **OpenLineage events** describe observed run boundaries and datasets for a particular execution.
- A dbt manifest by itself is not proof that a run succeeded. OpenLineage table-level events do not prove column-level lineage.

### 2. Show Docker and explain where files live

In PowerShell, from `demo-authenticated-ingestion\runtime`:

```powershell
docker compose ps
```

If Docker is installed in WSL instead of Docker Desktop, use the same Compose project through WSL:

```powershell
wsl -d Ubuntu -u root -- docker compose -f /mnt/e/EDI-Metadata_Lineage/demo-authenticated-ingestion/runtime/docker-compose.yml --env-file /mnt/e/EDI-Metadata_Lineage/demo-authenticated-ingestion/runtime/.env ps
```

Point out the data boundary:

- `warehouse` is the local business/demo database (`revenue_demo`). Its persistent Docker volume is `warehouse-data`.
- `airflow-db` is a different Postgres database (`airflow`) holding Airflow's own operational state. Its volume is `airflow-db-data`.
- Airflow and dbt run inside the Airflow containers. The project is mounted at `/opt/airflow/dbt_project`.
- dbt generates files in the host folder `E:\EDI-Metadata_Lineage\demo-authenticated-ingestion\runtime\dbt_project\target\`. In the container this is `/opt/airflow/dbt_project/target/`.
- Those target files are generated outputs, not hand-authored fixtures. They are git-ignored and regenerated on each dbt build.
- The runner uses read-only file endpoints to let the signed-in Kairos browser import the two JSON artifacts. Binary/source contents are not uploaded by this flow.

### 3. Show Airflow

1. Open `http://localhost:8080` and sign in with the local demo Airflow account. Keep its credentials private.
2. Open DAG **`enterprise_revenue_dbt_to_kairos`** and its latest run.
3. Show the three ordered tasks and their green success states:
   - `ingest_new_demo_batch`
   - `dbt_build`
   - `publish_openlineage_to_kairos`
4. Open `dbt_build` logs. Show dbt version, successful model builds, and test totals.
5. Open `publish_openlineage_to_kairos` logs. Show the JSON summary with `sent`, `accepted`, `evidence_created`, and `edges_created`. Do not scroll to or reveal environment values.

Explain: “Airflow records which task ran, when, and whether it succeeded. It does not perform the SQL transformations itself. It launches dbt and then the event publisher.”

### 4. Show the generated dbt artifacts

In File Explorer open:

```text
E:\EDI-Metadata_Lineage\demo-authenticated-ingestion\runtime\dbt_project\target\
```

Show `manifest.json` and `run_results.json` by filename and modified time. For a quick, safe summary in PowerShell (no secrets or customer-level rows):

```powershell
$target = 'E:\EDI-Metadata_Lineage\demo-authenticated-ingestion\runtime\dbt_project\target'
$manifest = Get-Content "$target\manifest.json" -Raw | ConvertFrom-Json
$results = Get-Content "$target\run_results.json" -Raw | ConvertFrom-Json
[pscustomobject]@{
  Project = $manifest.metadata.project_name
  ManifestVersion = $manifest.metadata.dbt_schema_version
  InvocationId = $results.metadata.invocation_id
  GeneratedAt = $results.metadata.generated_at
  ModelAndTestResults = $results.results.Count
}
```

Say: “dbt wrote these files after the build. The manifest is the project map; run-results is the outcome of this invocation. Kairos ingests both after this run.”

### 5. Show the actual warehouse database

Use a query-only view. For Docker Desktop, from the runtime folder:

```powershell
docker compose exec -T warehouse psql -U postgres -d revenue_demo -c "select table_schema, table_name from information_schema.tables where table_schema in ('raw_enterprise','staging','analytics') order by table_schema, table_name;"
```

To show the latest generated batch without exposing customer names or payment details:

```powershell
docker compose exec -T warehouse psql -U postgres -d revenue_demo -c "select b.airflow_run_id, b.batch_id, count(distinct o.order_id) as orders, count(distinct p.payment_id) as payments from raw_enterprise.demo_run_batches b left join raw_enterprise.orders_feed o on o.ingestion_batch_id=b.batch_id left join raw_enterprise.payments_feed p on p.ingestion_batch_id=b.batch_id group by b.airflow_run_id,b.batch_id order by max(b.captured_at) desc limit 3;"
```

Show the dbt result for the latest run:

```powershell
docker compose exec -T warehouse psql -U postgres -d revenue_demo -c "select airflow_run_id, batch_id, settled_order_count, gross_revenue from analytics.fct_demo_run_revenue order by revenue_date desc limit 5;"
```

Say: “The first Airflow task inserts one synthetic order plus its settled payment and records the Airflow run ID. dbt reads that source batch and materializes the analytics result. Each new trigger gets a new run ID and batch, so this table can show a new row for the run.”

If using WSL Docker, the equivalent command shape is:

```powershell
wsl -d Ubuntu -u root -- docker compose -f /mnt/e/EDI-Metadata_Lineage/demo-authenticated-ingestion/runtime/docker-compose.yml --env-file /mnt/e/EDI-Metadata_Lineage/demo-authenticated-ingestion/runtime/.env exec -T warehouse psql -U postgres -d revenue_demo -c "select airflow_run_id, batch_id, settled_order_count, gross_revenue from analytics.fct_demo_run_revenue order by revenue_date desc limit 5;"
```

### 6. Return to Kairos and show what arrived

After the run button completes:

1. **Lineage → Pipeline runs**: find the newest `kairos_demo_...` execution. Explain that Kairos stores run history from the OpenLineage events; it is distinct from Airflow's internal metadata database.
2. Open **Lineage → Visual explorer** and inspect a dbt model such as `fct_demo_run_revenue`. Show upstream/downstream datasets and the selected asset details.
3. Open **Catalog → All assets** and search the dbt project/model names. The committed manifest import supplies declared catalog structure and metadata. Manifest declarations are shown as declarations; workspace-assigned ownership and approvals still require the corresponding Kairos governance action.
4. If asked about columns, say: “This pipeline publishes table-level OpenLineage boundaries. It does not claim column-to-column lineage. Column lineage appears only when explicit column mappings/evidence exist.”
5. If asked about domains, owner IDs, or stewardship: dbt `meta`/tags are declarations. They are not automatically verified business-owner assignments, stewardship approvals, or PII classifications.

## Database quick reference

The project has two independent PostgreSQL containers:

| Container | Database | Purpose | Main things to inspect |
| --- | --- | --- | --- |
| `warehouse` | `revenue_demo` | Demo source data and dbt relations | `raw_enterprise.*`, `staging.*`, `analytics.*` |
| `airflow-db` | `airflow` | Airflow orchestration state | `dag_run`, `task_instance`, XCom and Airflow metadata |
| Kairos hosted Postgres | workspace catalog DB | Assets, raw events, run/evidence records, lineage | Inspect through the signed-in Kairos app and its API |

The Airflow UI is the clearest way to show its metadata DB. If you show a SQL query there, query only status and IDs; never show the credential environment.

## Verified rehearsal on 2 December 2026

The successful run used:

- Airflow run: `kairos_demo_20261202T034650_543e2e`
- Airflow task states: ingest `success`, dbt `success`, publish `success`
- dbt Core: `1.8.2`
- dbt result: 5 models built; 23 tests passed; 0 warnings; 0 errors; 0 skipped
- Warehouse: one matching batch, one order, one payment; `fct_demo_run_revenue` contained the same Airflow run and batch IDs with one settled order
- Kairos signed event delivery: 58 sent, 58 accepted; 8 runtime evidence records and 2 observed edges created by the current ingestion rules

Those counts describe this run and this build. Runtime evidence is scoped to qualifying COMPLETE events; accepted START/test events are stored as run/event history but do not themselves produce dataset lineage evidence.

Verification boundary: the successful rehearsal triggered the local runner directly, then verified Airflow, dbt, warehouse rows, and signed OpenLineage delivery. The dashboard's authenticated `folder_bundle` preview-and-commit is wired to run after the same button-triggered pipeline, and its parser is covered by tests, but that browser-session commit was not exercised during this command-line rehearsal. For the live presentation, trigger it from the signed-in dashboard so the manifest and run-results are also committed to the current user workspace.

## Important rehearsal cleanup

One earlier rehearsal happened while the Vercel API function was unable to start because its deployment dependency list omitted `openai`. The local dbt models/tests succeeded but the publisher task failed, and the runner correctly marked that run failed. Production was repaired and redeployed; `/healthz` and auth configuration were checked, followed by the successful run above.

An even earlier pre-fix rehearsal exposed a stale-artifact bug: an old Airflow publisher leaf could succeed after upstream ingestion/dbt failed and publish an older target directory. The DAG and local runner now check upstream task states and artifact timestamps before reporting success. Do not present the earlier rehearsal run as a valid run; present the latest green Airflow run above.

## Short closing line

> “PostgreSQL held the source and transformed tables. Airflow orchestrated a unique run. dbt built and tested the models and generated the artifacts. Kairos received authenticated run events and the generated project metadata, then displayed catalog structure separately from runtime-observed lineage.”
