{# One row per scheme per date: the price history that return calculations will read. #}
select
    nav_key,
    scheme_code,
    nav_date,
    nav,
    file_id
from {{ ref('stg_nav') }}
