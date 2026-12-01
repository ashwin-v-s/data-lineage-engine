{{ config(meta={"owner": "finance-analytics", "owner_id": "demo:user:finance-analytics", "steward": "data-governance", "steward_id": "demo:steward:data-governance", "domain": "Finance & Revenue", "domain_id": "finance-revenue", "data_product": "Revenue Operations"}) }}

select
    ingestion_batch_id as batch_id,
    airflow_run_id,
    min(order_date) as revenue_date,
    count(distinct order_id) as settled_order_count,
    sum(order_total)::numeric(14, 2) as gross_revenue
from {{ ref('stg_orders_enriched') }}
where ingestion_batch_id is not null
group by ingestion_batch_id, airflow_run_id
