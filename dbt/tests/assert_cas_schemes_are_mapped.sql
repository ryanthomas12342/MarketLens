{{ config(severity='warn') }}
{#
  A warning, not an error: a scheme that has merged or closed may no longer be in AMFI's current
  file, so its ISIN will not map. Your transactions are still stored; only the link to NAVs is
  missing, so a return calculation must say so for that scheme and not guess.
#}
select cas_scheme_id, scheme_name, isin
from {{ ref('cas_scheme_check') }}
where status = 'unmapped'
