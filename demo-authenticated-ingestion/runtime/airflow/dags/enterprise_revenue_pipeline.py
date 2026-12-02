"""Runs a real local Postgres -> dbt -> signed OpenLineage -> Kairos demo."""

from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import sys
import uuid

from airflow import DAG
from airflow.exceptions import AirflowException
from airflow.operators.bash import BashOperator
from airflow.operators.python import PythonOperator
from sec_companyfacts import fetch_annual_revenue, upsert_annual_revenue


def load_run_batch(**context):
    """Refresh official SEC facts and add one run-specific demo order batch."""
    import psycopg2

    sec_revenue_rows = fetch_annual_revenue()
    airflow_run_id = str(context["run_id"])
    digest = hashlib.sha256(airflow_run_id.encode("utf-8")).digest()
    batch_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"kairos-demo-batch:{airflow_run_id}"))
    customer_id = 101 + int.from_bytes(digest[:2], "big") % 5
    order_total = 25 + int.from_bytes(digest[2:4], "big") % 476
    logical_date = context["logical_date"].date()

    conn = psycopg2.connect(
        host=os.environ["DBT_HOST"],
        port=int(os.environ.get("DBT_PORT", "5432")),
        dbname=os.environ["DBT_DATABASE"],
        user=os.environ["DBT_USER"],
        password=os.environ["DBT_PASSWORD"],
        connect_timeout=10,
    )
    try:
        with conn:
            with conn.cursor() as cur:
                # The warehouse volume can outlive this demo's init script.
                # Apply the additive demo schema here as well so existing
                # local volumes upgrade safely without deleting their data.
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS raw_enterprise.demo_run_batches (
                        batch_id UUID PRIMARY KEY,
                        airflow_run_id TEXT NOT NULL UNIQUE,
                        captured_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                        source_name TEXT NOT NULL DEFAULT 'kairos_authenticated_demo'
                    )
                    """
                )
                cur.execute(
                    "ALTER TABLE raw_enterprise.orders_feed ADD COLUMN IF NOT EXISTS ingestion_batch_id UUID REFERENCES raw_enterprise.demo_run_batches(batch_id)"
                )
                cur.execute(
                    "ALTER TABLE raw_enterprise.payments_feed ADD COLUMN IF NOT EXISTS ingestion_batch_id UUID REFERENCES raw_enterprise.demo_run_batches(batch_id)"
                )
                cur.execute(
                    "CREATE UNIQUE INDEX IF NOT EXISTS orders_feed_ingestion_batch_id_uidx ON raw_enterprise.orders_feed (ingestion_batch_id)"
                )
                cur.execute(
                    "CREATE UNIQUE INDEX IF NOT EXISTS payments_feed_ingestion_batch_id_uidx ON raw_enterprise.payments_feed (ingestion_batch_id)"
                )
                upsert_annual_revenue(cur, sec_revenue_rows)
                cur.execute("CREATE SEQUENCE IF NOT EXISTS raw_enterprise.orders_feed_order_id_seq START WITH 6001")
                cur.execute("CREATE SEQUENCE IF NOT EXISTS raw_enterprise.payments_feed_payment_id_seq START WITH 9007")
                cur.execute(
                    "ALTER TABLE raw_enterprise.orders_feed ALTER COLUMN order_id SET DEFAULT nextval('raw_enterprise.orders_feed_order_id_seq')"
                )
                cur.execute(
                    "ALTER TABLE raw_enterprise.payments_feed ALTER COLUMN payment_id SET DEFAULT nextval('raw_enterprise.payments_feed_payment_id_seq')"
                )
                cur.execute(
                    "SELECT setval('raw_enterprise.orders_feed_order_id_seq', GREATEST(COALESCE(MAX(order_id), 6000) + 1, 6001), false) FROM raw_enterprise.orders_feed"
                )
                cur.execute(
                    "SELECT setval('raw_enterprise.payments_feed_payment_id_seq', GREATEST(COALESCE(MAX(payment_id), 9006) + 1, 9007), false) FROM raw_enterprise.payments_feed"
                )
                cur.execute(
                    """
                    INSERT INTO raw_enterprise.demo_run_batches
                        (batch_id, airflow_run_id, source_name)
                    VALUES (%s::uuid, %s, 'kairos_authenticated_demo')
                    ON CONFLICT (airflow_run_id) DO NOTHING
                    RETURNING batch_id::text
                    """,
                    (batch_id, airflow_run_id),
                )
                inserted = cur.fetchone()
                if not inserted:
                    cur.execute(
                        "SELECT batch_id::text FROM raw_enterprise.demo_run_batches WHERE airflow_run_id = %s",
                        (airflow_run_id,),
                    )
                    existing = cur.fetchone()
                    if not existing:
                        raise RuntimeError("The source batch could not be resolved after an idempotent retry.")
                    batch_id = existing[0]
                else:
                    cur.execute(
                        """
                        INSERT INTO raw_enterprise.orders_feed
                            (customer_id, order_date, order_total, order_status, ingestion_batch_id)
                        VALUES (%s, %s, %s, 'complete', %s::uuid)
                        RETURNING order_id
                        """,
                        (customer_id, logical_date, order_total, batch_id),
                    )
                    order_id = cur.fetchone()[0]
                    cur.execute(
                        """
                        INSERT INTO raw_enterprise.payments_feed
                            (order_id, payment_status, settled_at, ingestion_batch_id)
                        VALUES (%s, 'settled', now(), %s::uuid)
                        """,
                        (order_id, batch_id),
                    )
    finally:
        conn.close()

    return {
        "batch_id": batch_id,
        "airflow_run_id": airflow_run_id,
        "customer_id": customer_id,
        "sec_company": sec_revenue_rows[0]["company_name"],
        "sec_annual_periods_refreshed": len(sec_revenue_rows),
    }


def publish_openlineage(**context):
    """Publish only artifacts created by a successful current-run dbt build."""
    dag_run = context["dag_run"]
    required_tasks = ("ingest_new_demo_batch", "dbt_build")
    states = {}
    for task_id in required_tasks:
        task_instance = dag_run.get_task_instance(task_id=task_id)
        states[task_id] = task_instance.state if task_instance else None
    if any(state != "success" for state in states.values()):
        raise AirflowException(
            "OpenLineage was not published because the current run did not complete "
            f"its source batch and dbt build: {states}"
        )

    sys.path.insert(0, "/opt/airflow")
    import emit_openlineage

    target_dir = Path("/opt/airflow/dbt_project/target")
    events = emit_openlineage.build_events(
        target_dir,
        str(context["run_id"]),
        context["logical_date"].isoformat(),
    )
    outcomes = emit_openlineage.post_events(
        os.environ["KAIROS_OPENLINEAGE_ENDPOINT"],
        os.environ["KAIROS_WEBHOOK_SIGNING_SECRET"],
        events,
    )
    print(json.dumps({
        "sent": len(events),
        "accepted": sum(int(item.get("accepted", 0)) for item in outcomes),
        "batches": outcomes,
    }))


with DAG(
    dag_id="enterprise_revenue_dbt_to_kairos",
    description="Build demo revenue marts with dbt and send runtime OpenLineage to Kairos.",
    start_date=datetime(2026, 1, 1),
    schedule="@daily",
    catchup=False,
    max_active_runs=1,
    tags=["demo", "dbt", "openlineage"],
) as dag:
    ingest = PythonOperator(
        task_id="ingest_new_demo_batch",
        python_callable=load_run_batch,
    )

    build = BashOperator(
        task_id="dbt_build",
        bash_command=(
            "cd /opt/airflow/dbt_project && "
            "dbt build --profiles-dir . --target demo"
        ),
        append_env=True,
    )

    publish = PythonOperator(
        task_id="publish_openlineage_to_kairos",
        python_callable=publish_openlineage,
        trigger_rule="all_done",
    )

    ingest >> build >> publish
