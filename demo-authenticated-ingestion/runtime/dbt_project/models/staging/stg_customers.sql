select
    customer_id,
    full_name,
    lower(email) as email,
    signup_date,
    region
from {{ source('enterprise', 'customers') }}
