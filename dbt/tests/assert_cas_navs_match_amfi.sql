{#
  The NAV printed on the statement must equal AMFI's NAV for the same scheme and date. Returns the
  schemes where both exist and differ. A scheme with no AMFI NAV for that date is not a failure:
  only the watchlist has history, so most schemes cannot be compared.
#}
select cas_scheme_id, scheme_name, valuation_date, statement_nav, amfi_nav
from {{ ref('cas_scheme_check') }}
where status = 'mismatch'
