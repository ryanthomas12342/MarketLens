{#
  An independent check on the statement: for each scheme in the newest import, the NAV printed
  at the end of the statement against AMFI's NAV for the same date, which came from a different
  source. If they disagree, either the PDF was misread or our NAV data is wrong; both matter.

  status: match        the two NAVs agree to 0.0001 (the statement prints 4 decimals)
          mismatch     both exist and differ: the tests fail on this
          no_amfi_nav  scheme found, but we hold no NAV for that date (only the watchlist has history)
          unmapped     the ISIN is missing, or AMFI no longer lists it
#}
with latest_import as (
    select id as import_id
    from {{ source('raw', 'cas_import') }}
    order by period_to desc, imported_at desc, id desc
    limit 1
),

isin_to_scheme as (
    select isin_payout_or_growth as isin, scheme_code
    from {{ ref('dim_scheme') }}
    where isin_payout_or_growth is not null
    union
    select isin_reinvestment as isin, scheme_code
    from {{ ref('dim_scheme') }}
    where isin_reinvestment is not null
),

statement_schemes as (
    select scheme.*
    from {{ source('raw', 'cas_scheme') }} as scheme
    inner join latest_import on latest_import.import_id = scheme.import_id
)

select
    statement_schemes.id as cas_scheme_id,
    statement_schemes.folio_last4,
    statement_schemes.scheme_name,
    statement_schemes.isin,
    isin_to_scheme.scheme_code,
    statement_schemes.valuation_date,
    statement_schemes.valuation_nav as statement_nav,
    fct_nav_daily.nav as amfi_nav,
    fct_nav_daily.source as amfi_source,
    case
        when isin_to_scheme.scheme_code is null then 'unmapped'
        when fct_nav_daily.nav is null then 'no_amfi_nav'
        when abs(fct_nav_daily.nav - statement_schemes.valuation_nav) <= 0.0001 then 'match'
        else 'mismatch'
    end as status
from statement_schemes
left join isin_to_scheme on isin_to_scheme.isin = statement_schemes.isin
left join {{ ref('fct_nav_daily') }} as fct_nav_daily
    on fct_nav_daily.scheme_code = isin_to_scheme.scheme_code
    and fct_nav_daily.nav_date = statement_schemes.valuation_date
