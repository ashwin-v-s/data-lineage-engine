"""Runs a real local Postgres -> dbt -> signed OpenLineage -> Kairos demo."""

from datetime import datetime

from airflow import DAG
from airflow.operators.bash import BashOperator


with DAG(
    dag_id="enterprise_revenue_dbt_to_kairos",
    description="Build demo revenue marts with dbt and send runtime OpenLineage to Kairos.",
    start_date=datetime(2026, 1, 1),
    schedule="@daily",
    catchup=False,
    max_active_runs=1,
    tags=["demo", "dbt", "openlineage"],
) as dag:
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

    build >> publish
