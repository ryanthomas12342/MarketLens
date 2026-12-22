{#
  One row per scheme code (one specific variant of a fund, e.g. "Direct Plan, Growth").
  Descriptive columns come from the scheme's most recent NAV row. We only have a few days of
  history, so we cannot yet tell whether names change over time.

  is_recently_priced only says the scheme has a NAV within 7 days of the newest date in our
  data. It does NOT say the scheme is open for investment.
#}
with latest as (
    select distinct on (scheme_code)
        scheme_code,
        scheme_name,
        amc,
        category,
        isin_payout_or_growth,
        isin_reinvestment,
        plan_type,
        option_class,
        plan_raw,
        option_raw
    from {{ ref('stg_nav') }}
    order by scheme_code, nav_date desc
),

stats as (
    select
        scheme_code,
        min(nav_date) as first_nav_date,
        max(nav_date) as last_nav_date,
        count(*) as nav_observations
    from {{ ref('stg_nav') }}
    group by scheme_code
),

newest as (
    select max(nav_date) as newest_nav_date_in_data from {{ ref('stg_nav') }}
)

select
    latest.*,
    stats.first_nav_date,
    stats.last_nav_date,
    stats.nav_observations,
    stats.last_nav_date >= newest.newest_nav_date_in_data - 7 as is_recently_priced
from latest
inner join stats using (scheme_code)
cross join newest
