{{ config(meta={"owner": "finance-analytics", "domain": "Finance & Revenue"}) }}

select
    order_date as revenue_date,
    count(distinct order_id) as settled_order_count,
    sum(order_total)::numeric(14, 2) as gross_revenue
from {{ ref('stg_orders_enriched') }}
group by order_date
