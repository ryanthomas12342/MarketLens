{#
  The Python parsers already reject future dates (liquid and overnight funds may be up to 4
  days ahead). This repeats the loosest form of that rule in SQL, for both sources, in case
  anything ever bypasses a parser. "Today" is the date the file was fetched, in India.
#}
with all_navs as (
    select nav_key, scheme_code, nav_date, file_id from {{ ref('stg_nav') }}
    union all
    select nav_key, scheme_code, nav_date, file_id from {{ ref('stg_nav_history') }}
)

select all_navs.*
from all_navs
inner join {{ source('raw', 'amfi_file') }} as file on file.id = all_navs.file_id
where all_navs.nav_date > (file.fetched_at at time zone 'Asia/Kolkata')::date + 4
