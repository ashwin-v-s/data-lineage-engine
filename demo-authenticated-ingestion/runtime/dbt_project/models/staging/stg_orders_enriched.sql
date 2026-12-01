with orders as (
    select * from {{ source('enterprise', 'orders_feed') }}
),
payments as (
    select * from {{ source('enterprise', 'payments_feed') }}
)
select
    orders.order_id,
    orders.customer_id,
    orders.order_date,
    orders.order_total,
    orders.ingestion_batch_id,
    batches.airflow_run_id,
    payments.payment_status,
    payments.settled_at
from orders
inner join payments using (order_id)
inner join {{ source('enterprise', 'demo_run_batches') }} as batches
    on orders.ingestion_batch_id = batches.batch_id
where orders.order_status = 'complete'
  and payments.payment_status = 'settled'
