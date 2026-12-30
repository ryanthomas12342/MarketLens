{#
  The mapping to AMFI schemes must neither lose nor duplicate a transaction (an ISIN listed under
  two scheme codes would duplicate it). Returns a row if the newest import's raw transaction
  count differs from fct_transaction, or if units no longer add up per scheme.
#}
with newest as (
    select id as import_id
    from {{ source('raw', 'cas_import') }}
    order by period_to desc, imported_at desc, id desc
    limit 1
),

counts as (
    select
        (
            select count(*)
            from {{ source('raw', 'cas_transaction') }} as transaction
            inner join {{ source('raw', 'cas_scheme') }} as scheme on scheme.id = transaction.cas_scheme_id
            inner join newest on newest.import_id = scheme.import_id
        ) as raw_rows,
        (select count(*) from {{ ref('fct_transaction') }}) as fact_rows
),

units_by_scheme as (
    select
        scheme.id,
        scheme.open_units + coalesce(sum(transaction.units), 0) as calculated_close,
        scheme.close_units
    from {{ source('raw', 'cas_scheme') }} as scheme
    inner join newest on newest.import_id = scheme.import_id
    left join {{ source('raw', 'cas_transaction') }} as transaction on transaction.cas_scheme_id = scheme.id
    group by scheme.id, scheme.open_units, scheme.close_units
)

select 'row count differs' as problem, raw_rows::text as detail from counts where raw_rows <> fact_rows
union all
select 'units do not reconcile', id::text from units_by_scheme where calculated_close <> close_units
