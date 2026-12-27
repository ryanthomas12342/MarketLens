{#
  Nothing may be lost or invented between raw and the marts. Returns a row if counts differ.
  Expected fact rows = daily rows + history rows - the (scheme, date) pairs present in both.
#}
with counts as (
    select
        (select count(*) from {{ source('raw', 'nav') }}) as raw_daily_rows,
        (select count(*) from {{ source('raw', 'nav_history') }}) as raw_history_rows,
        (
            select count(*)
            from {{ source('raw', 'nav_history') }} as history
            inner join {{ source('raw', 'nav') }} as daily using (scheme_code, nav_date)
        ) as overlap_rows,
        (select count(*) from {{ ref('fct_nav_daily') }}) as fact_rows,
        (select count(distinct scheme_code) from {{ source('raw', 'nav') }}) as raw_schemes,
        (select count(*) from {{ ref('dim_scheme') }}) as dim_rows
)

select * from counts
where fact_rows <> raw_daily_rows + raw_history_rows - overlap_rows
   or raw_schemes <> dim_rows
