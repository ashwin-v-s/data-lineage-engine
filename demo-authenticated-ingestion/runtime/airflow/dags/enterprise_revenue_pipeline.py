"""Runs a real local Postgres -> dbt -> signed OpenLineage -> Kairos demo."""

from datetime import datetime
import hashlib
import os
import uuid

from airflow import DAG
from airflow.operators.bash import BashOperator
from airflow.operators.python import PythonOperator


def load_run_batch(**context):
    """Add one idempotent synthetic source batch for this Airflow run."""
    import psycopg2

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

    return {"batch_id": batch_id, "airflow_run_id": airflow_run_id, "customer_id": customer_id}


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

    publish = BashOperator(
        task_id="publish_openlineage_to_kairos",
        bash_command=(
            "python /opt/airflow/emit_openlineage.py "
            "--target-dir /opt/airflow/dbt_project/target "
            "--airflow-run-id '{{ run_id }}' "
            "--airflow-logical-date '{{ logical_date.isoformat() }}'"
        ),
        append_env=True,
        trigger_rule="all_done",
    )

    ingest >> build >> publish
