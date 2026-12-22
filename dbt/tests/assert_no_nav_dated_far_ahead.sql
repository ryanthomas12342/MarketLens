{#
  The Python parser already rejects future dates (liquid and overnight funds may be up to 4
  days ahead). This repeats the loosest form of that rule in SQL, in case anything ever
  bypasses the parser. "Today" is the date the file was fetched, in India.
#}
select nav.*
from {{ ref('stg_nav') }} as nav
inner join {{ source('raw', 'amfi_file') }} as file on file.id = nav.file_id
where nav.nav_date > (file.fetched_at at time zone 'Asia/Kolkata')::date + 4
