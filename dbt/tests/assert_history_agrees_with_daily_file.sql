{#
  Two official feeds describe the same scheme and date, so their NAVs must be identical. Returns
  every overlapping pair that disagrees. A failure here means one feed revised a value, or one of
  our loaders is wrong: investigate before trusting either.
#}
select
    daily.scheme_code,
    daily.nav_date,
    daily.nav as daily_file_nav,
    history.nav as history_api_nav
from {{ ref('stg_nav') }} as daily
inner join {{ ref('stg_nav_history') }} as history
    on history.scheme_code = daily.scheme_code and history.nav_date = daily.nav_date
where history.nav <> daily.nav
