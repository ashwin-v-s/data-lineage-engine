{{ config(meta={"owner": "finance-analytics", "domain": "Finance & Revenue", "authority": "U.S. Securities and Exchange Commission", "classification": "PUBLIC_FILING"}) }}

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
    revenue_usd::numeric(20, 2) as revenue_usd,
    source_url,
    fetched_at
from {{ source('enterprise', 'sec_company_annual_revenue') }}
where form = '10-K'
  and revenue_usd > 0
