{# A test is a query that returns the BAD rows. Zero rows means the test passes. #}
select * from {{ ref('fct_nav_daily') }}
where nav <= 0
