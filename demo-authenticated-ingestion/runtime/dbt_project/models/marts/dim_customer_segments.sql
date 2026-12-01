{{ config(meta={"owner": "customer-analytics", "domain": "Customer Management"}) }}

select
    customers.customer_id,
    customers.region,
    count(orders.order_id) as settled_orders,
    coalesce(sum(orders.order_total), 0)::numeric(14, 2) as lifetime_value,
    case
        when coalesce(sum(orders.order_total), 0) >= 200 then 'high_value'
        when coalesce(sum(orders.order_total), 0) >= 100 then 'growing'
        else 'new_or_low_activity'
    end as customer_segment
from {{ ref('stg_customers') }} as customers
left join {{ ref('stg_orders_enriched') }} as orders using (customer_id)
group by customers.customer_id, customers.region
