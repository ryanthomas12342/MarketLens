{#
  Staging for CAS transactions: the three raw tables joined into one row per transaction, with
  the import and scheme it came from. Nothing is chosen or dropped here; which import counts is
  decided in fct_transaction. Personal details never reach raw, so none can appear here.
#}
select
    transaction.id as transaction_id,
    cas_import.id as import_id,
    cas_import.imported_at,
    cas_import.period_from,
    cas_import.period_to,
    scheme.id as cas_scheme_id,
    scheme.folio_hash,
    scheme.folio_last4,
    scheme.isin,
    scheme.amfi_code,
    scheme.scheme_name,
    transaction.row_number,
    transaction.tx_date,
    transaction.tx_type,
    transaction.amount,
    transaction.units,
    transaction.nav,
    transaction.nav_derived,
    transaction.balance
from {{ source('raw', 'cas_transaction') }} as transaction
inner join {{ source('raw', 'cas_scheme') }} as scheme on scheme.id = transaction.cas_scheme_id
inner join {{ source('raw', 'cas_import') }} as cas_import on cas_import.id = scheme.import_id
