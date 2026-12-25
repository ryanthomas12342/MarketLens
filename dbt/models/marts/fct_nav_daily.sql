{#
  One row per scheme per date: the price history that return calculations will read.

  Two sources feed it. Where both have the same scheme and date, the daily file's row is kept
  (it is the richer record); the history row is dropped, and
  tests/assert_history_agrees_with_daily_file.sql checks the two had the same NAV.
  `source` says where each row came from.
#}
with daily as (
    select nav_key, scheme_code, nav_date, nav, 'daily_file' as source, file_id
    from {{ ref('stg_nav') }}
),

history_only as (
    select history.nav_key, history.scheme_code, history.nav_date, history.nav,
           'history_api' as source, history.file_id
    from {{ ref('stg_nav_history') }} as history
    where not exists (
        select 1 from daily
        where daily.scheme_code = history.scheme_code and daily.nav_date = history.nav_date
    )
)

select * from daily
union all
select * from history_only
