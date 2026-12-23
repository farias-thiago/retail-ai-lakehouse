{#
  An SCD2 table is valid when, per key: exactly one current version, versions are contiguous (each valid_to is the
  next valid_from), no two versions start at the same time, and only the last version can be current.
  Returns the offending keys.
#}
{% test scd2_valid_history(model, key) %}
with ordered as (
    select {{ key }}, valid_from, valid_to, is_current,
           lead(valid_from) over (partition by {{ key }} order by valid_from) as next_from,
           count(*) over (partition by {{ key }}, valid_from) as same_start
    from {{ model }}
),
problems as (
    select {{ key }}, 'not contiguous' as problem from ordered
    where next_from is not null and valid_to is distinct from next_from
    union all
    select {{ key }}, 'current is not last' from ordered where is_current and next_from is not null
    union all
    select {{ key }}, 'two versions start together' from ordered where same_start > 1
    union all
    select {{ key }}, 'current count <> 1' from ordered group by {{ key }} having count_if(is_current) <> 1
)
select * from problems
{% endtest %}
