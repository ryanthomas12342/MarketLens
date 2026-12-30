{#
  Your mutual fund transactions, from the newest CAS import only.

  Every accepted import is a complete history (a statement that does not open at zero units is
  refused when it is imported), so the newest one replaces older ones and nothing is lost. Merging
  imports instead could drop two genuine, identical purchases on the same day. "Newest" means the
  latest statement end date, then the latest import time.

  scheme_code links to dim_scheme through the ISIN, using AMFI's own ISINs (not the PDF library's
  lookup). It is NULL where the ISIN is missing or no longer in AMFI's file, for example a fund
  that has merged away. Those rows are kept, never dropped, and a warning test counts them.
#}
with latest_import as (
    select import_id
    from {{ ref('stg_cas_transaction') }}
    order by period_to desc, imported_at desc, import_id desc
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
)

select
    transactions.transaction_id,
    transactions.import_id,
    transactions.folio_hash,
    transactions.folio_last4,
    transactions.isin,
    isin_to_scheme.scheme_code,
    transactions.scheme_name,
    transactions.row_number,
    transactions.tx_date,
    transactions.tx_type,
    transactions.amount,
    transactions.units,
    transactions.nav,
    transactions.nav_derived,
    transactions.balance
from {{ ref('stg_cas_transaction') }} as transactions
inner join latest_import using (import_id)
left join isin_to_scheme on isin_to_scheme.isin = transactions.isin
