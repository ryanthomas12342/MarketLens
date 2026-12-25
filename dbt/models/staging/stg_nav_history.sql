{#
  Staging for NAVs from AMFI's per-scheme history API. It has no category, ISINs or AMC
  breakdown, so this model carries only what that source provides. Plan and option stay as raw
  text: classification happens once, from the daily file, in stg_nav.
#}
select
    md5(scheme_code::text || '|' || nav_date::text) as nav_key,
    scheme_code,
    nav_date,
    nav,
    mf_name,
    scheme_name,
    plan as plan_raw,
    option as option_raw,
    published_at,
    file_id
from {{ source('raw', 'nav_history') }}
