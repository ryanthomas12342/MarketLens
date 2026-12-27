{#
  Staging: one model per source table. Rename, tidy and derive; no joins or business logic.

  plan_type   comes from the plan column only. A missing plan is "Unknown": it is NOT guessed
              from the scheme name (none of the 5,591 schemes with no plan say "Direct").
  option_class groups ~340 spellings into a few classes by clear keywords. "Unclaimed" plans
              hold payouts nobody collected; they are neither ordinary growth nor IDCW options
              (some names contain both words), so they are "Other". Then IDCW is tested before
              Growth. Original text stays in plan_raw / option_raw.
#}
select
    md5(scheme_code::text || '|' || nav_date::text) as nav_key,
    scheme_code,
    nav_date,
    nav,
    scheme_name,
    amc,
    category,
    {#
      category_clean: AMFI spells the same category differently over time ("Equity Scheme -" vs
      "Equity Schemes -", "Debt Scheme -" vs "Income/Debt Oriented Schemes -"). Strip the
      "Open Ended Schemes(...)" wrapper and unify those two. Other differences remain visible.
    #}
    regexp_replace(
        regexp_replace(
            regexp_replace(category, '^(Open|Close|Interval) Ended Schemes\((.*)\)$', '\2'),
            '^Income/Debt Oriented Schemes', 'Debt Scheme'
        ),
        '^(\w+) Schemes - ', '\1 Scheme - '
    ) as category_clean,
    isin_payout_or_growth,
    isin_reinvestment,
    case
        when plan ilike 'direct%' then 'Direct'
        when plan ilike 'regular%' then 'Regular'
        else 'Unknown'
    end as plan_type,
    case
        when option is null then 'Unknown'
        when option ilike '%unclaimed%' then 'Other'
        when option ilike any (array['%idcw%', '%dividend%', '%income distribution%']) then 'IDCW'
        when option ilike '%growth%' then 'Growth'
        else 'Other'
    end as option_class,
    plan as plan_raw,
    option as option_raw,
    file_id
from {{ source('raw', 'nav') }}
