select cik, fiscal_year, period_end
from {{ ref('stg_sec_company_revenue') }}
group by cik, fiscal_year, period_end
having count(*) > 1
