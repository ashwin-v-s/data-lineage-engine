# How to Run the dbt + Airflow + OpenLineage Demo Pipeline
## For Every Team Member — Step by Step

**What this does:**  
Runs a real dbt project inside Apache Airflow inside Docker on your laptop.  
When the pipeline finishes, it automatically sends OpenLineage events to the  
live Kairos app at `https://data-lineage-engine-5i2x.vercel.app`.  
You will see live pipeline runs, lineage edges, and runtime evidence appear in Kairos.

---

## Prerequisites (install these once)

### 1. Docker Desktop
- Download: https://www.docker.com/products/docker-desktop/
- Install and open it
- Make sure the whale icon appears in your taskbar system tray
- Leave it running in the background — you do not need to open it again

### 2. Git (you already have this)
- Verify: open PowerShell and run `git --version`

### 3. Python 3.11+ (you already have this)
- Verify: `python --version`

---

## One-Time Setup (do this once per machine)

### Step 1 — Pull the latest code
Open PowerShell and run:
```powershell
cd e:\EDI-Metadata_Lineage
git pull jat-fork main
```

### Step 2 — Create your .env file
```powershell
cd e:\EDI-Metadata_Lineage\demo-authenticated-ingestion\runtime
Copy-Item .env.example .env
```

Now open `.env` in Notepad and fill in these values:
```
AIRFLOW_ADMIN_USERNAME=demo-operator
AIRFLOW_ADMIN_PASSWORD=Demo1234!Kairos
AIRFLOW_SECRET_KEY=kairos-demo-secret-key-32-bytes!!
AIRFLOW_DB_PASSWORD=airflowdb-demo-pass-1234
WAREHOUSE_PASSWORD=warehouse-demo-pass-5678

KAIROS_OPENLINEAGE_ENDPOINT=https://data-lineage-engine-5i2x.vercel.app/api/v1/ingest/openlineage
KAIROS_WEBHOOK_SIGNING_SECRET=<ASK JATIN FOR THIS VALUE>
```

> The `KAIROS_WEBHOOK_SIGNING_SECRET` is in Vercel → Project Settings → Environment Variables.  
> Ask Jatin for the current value. Never share it in chat or commit it to git.

### Step 3 — Build and initialize Airflow (run once)
```powershell
cd e:\EDI-Metadata_Lineage\demo-authenticated-ingestion\runtime
docker compose up --build airflow-init
```
Wait until you see: `airflow-init exited with code 0`  
This creates the database and admin user. Takes 2–5 minutes first time.

---

## Running the Pipeline (every demo / every time)

### Step 4 — Start Airflow
```powershell
cd e:\EDI-Metadata_Lineage\demo-authenticated-ingestion\runtime
docker compose up -d airflow-webserver airflow-scheduler
```
Wait 30 seconds, then open: **http://localhost:8080**

### Step 5 — Sign into Airflow
- Username: `demo-operator`
- Password: whatever you set in `AIRFLOW_ADMIN_PASSWORD`

### Step 6 — Trigger the pipeline
1. Find the DAG called `enterprise_revenue_dbt_to_kairos`
2. Click the toggle on the left to **unpause** it (turns blue)
3. Click the **▶ Trigger DAG** button (play button on the right)
4. Watch the tasks run — green = success, red = failed

The pipeline runs these tasks in order:
```
insert_synthetic_batch
  → dbt_build  (runs all dbt models + tests)
    → publish_to_kairos  (sends OpenLineage events to Kairos)
```
Total runtime: ~2–3 minutes.

### Step 7 — See results in Kairos
Open **https://data-lineage-engine-5i2x.vercel.app** and go to:
- **Operations → Pipeline runs** → see the new run with job name + run ID
- **Lineage → Visual explorer** → open `fct_daily_revenue` → see `OBSERVED` edges
- **Trust & governance → Evidence** → see runtime evidence records

---

## If Something Goes Wrong

### Airflow won't start
```powershell
docker compose down
docker compose up --build airflow-init
docker compose up -d airflow-webserver airflow-scheduler
```

### "Cannot connect to Docker daemon"
Docker Desktop is not running. Open it from your Start menu and wait for the whale icon.

### DAG fails on `dbt_build` task
Click the failed task → **Log** tab → scroll to the bottom.  
Common causes:
- Warehouse container not healthy yet — wait 30 seconds and retry
- Wrong `WAREHOUSE_PASSWORD` in `.env` — check it matches

### DAG fails on `publish_to_kairos` task  
The OpenLineage webhook was rejected. Check:
- `KAIROS_WEBHOOK_SIGNING_SECRET` in `.env` matches the value in Vercel
- `KAIROS_OPENLINEAGE_ENDPOINT` URL is correct
- You are connected to the internet

### "Port 8080 already in use"
Something else is using port 8080. Run:
```powershell
docker compose down
# Change the port in docker-compose.yml from "8080:8080" to "8081:8080"
docker compose up -d airflow-webserver airflow-scheduler
# Then open http://localhost:8081 instead
```

### Completely reset everything (clean slate)
```powershell
docker compose down --volumes
docker compose up --build airflow-init
docker compose up -d airflow-webserver airflow-scheduler
```
This wipes all warehouse data and Airflow history. Use if something is badly broken.

---

## Stop the Pipeline (after demo)
```powershell
cd e:\EDI-Metadata_Lineage\demo-authenticated-ingestion\runtime
docker compose down
```
This stops the containers but keeps your data.  
Docker Desktop can be closed after this.

---

## What Each Person Runs During the Demo

| Person | Action | Shows in Kairos |
|--------|--------|-----------------|
| **Jatin** (M1 Platform) | Trigger DAG, show Airflow task log | Workspace isolation, auth token used for webhook |
| **Anushka** (M2 Ingestion) | Show `publish_to_kairos` task log — accepted events count | OpenLineage events stored, raw event JSON visible |
| **Ashwin** (M3 Catalog) | Open Visual explorer after pipeline runs | OBSERVED edges from real run events, search assets |
| **Gauree** (M4 Governance) | Open Pipeline runs → freshness panel | Freshness evaluation triggered, incident if SLA breach |
| **Pranav** (M5 Research) | Show evidence records for a dbt node | OBSERVED vs POSSIBLE, evidence state, run ID, timestamps |

---

## Quick Reference — Key URLs

| Thing | URL |
|-------|-----|
| Kairos live app | https://data-lineage-engine-5i2x.vercel.app |
| Local Airflow UI | http://localhost:8080 |
| OpenLineage endpoint | /api/v1/ingest/openlineage |
| Pipeline runs page | /runs (click Operations → Pipeline runs) |

---

## Architecture (what actually happens)

```
Your laptop
  Docker Desktop
  ├── warehouse (PostgreSQL)        ← synthetic orders/payments data
  ├── airflow-db (PostgreSQL)       ← Airflow metadata store  
  ├── airflow-scheduler             ← runs the DAG
  └── airflow-webserver             ← UI at localhost:8080
        │
        ├── Task: insert_synthetic_batch
        │     inserts 1 order + 1 payment into warehouse
        │
        ├── Task: dbt_build
        │     runs stg_orders_enriched, stg_customer_360,
        │           fct_daily_revenue, dim_customer_segments
        │     writes target/manifest.json + run_results.json
        │
        └── Task: publish_to_kairos
              reads manifest.json + run_results.json
              sends HMAC-signed OpenLineage events
              POST https://data-lineage-engine-5i2x.vercel.app/api/v1/ingest/openlineage

Kairos (Vercel + Supabase)
  receives events → stores raw_event → creates evidence (OBSERVED)
  → creates lineage_edge (DATASET granularity)
  → updates Pipeline runs view
  → triggers freshness evaluation if SLA configured
```

---

*Last updated: 2026-12-02 | Branch: main | Jatin (@Jat-in32006)*
