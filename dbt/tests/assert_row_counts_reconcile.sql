{# Nothing may be lost or invented between raw and the marts. Returns a row if counts differ. #}
with counts as (
    select
        (select count(*) from {{ source('raw', 'nav') }}) as raw_rows,
        (select count(*) from {{ ref('fct_nav_daily') }}) as fact_rows,
        (select count(distinct scheme_code) from {{ source('raw', 'nav') }}) as raw_schemes,
        (select count(*) from {{ ref('dim_scheme') }}) as dim_rows
)

select * from counts
where raw_rows <> fact_rows or raw_schemes <> dim_rows
