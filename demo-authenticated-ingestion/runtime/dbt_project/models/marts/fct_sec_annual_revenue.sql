{{ config(meta={"owner": "finance-analytics", "owner_id": "demo:user:finance-analytics", "steward": "data-governance", "steward_id": "demo:steward:data-governance", "domain": "Finance & Revenue", "domain_id": "finance-revenue", "data_product": "Public Company Revenue Benchmark", "authority": "U.S. Securities and Exchange Commission", "classification": "PUBLIC_FILING"}) }}

with reported as (
    select * from {{ ref('stg_sec_company_revenue') }}
),
compared as (
    select
        *,
        lag(revenue_usd) over (partition by cik order by period_end) as prior_year_revenue_usd
    from reported
)
select
    cik,
    company_name,
    ticker,
    fiscal_year,
    period_start,
    period_end,
    filing_date,
    form,
    accession_number,
    revenue_concept,
    revenue_usd,
    prior_year_revenue_usd,
    case
        when prior_year_revenue_usd is null or prior_year_revenue_usd = 0 then null
        else round(((revenue_usd - prior_year_revenue_usd) / prior_year_revenue_usd) * 100, 2)
    end as year_over_year_growth_pct,
    source_url
from compared
