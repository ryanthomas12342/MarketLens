{#
  One row per loaded history request: which scheme and dates we asked AMFI for, and when.
  It lets us tell "AMFI has no NAV for that date" from "we never asked".
  fetched_on is the India date, because NAV dates are India dates.
#}
select
    id as file_id,
    substring(source_url from 'sd_id=(\d+)')::integer as scheme_code,
    substring(source_url from 'from_date=(\d{4}-\d{2}-\d{2})')::date as from_date,
    substring(source_url from 'to_date=(\d{4}-\d{2}-\d{2})')::date as to_date,
    (fetched_at at time zone 'Asia/Kolkata')::date as fetched_on,
    rejected_count
from {{ source('raw', 'amfi_file') }}
where source_url like '%/api/nav-history?%'
