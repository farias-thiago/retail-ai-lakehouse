{#
  SCD Type 2 history built from a snapshot plus a change feed with full after-images.

  Why rebuild instead of MERGE: change feeds deliver late, out of order and twice. A MERGE that only closes the
  current version cannot place an event that happened *before* the current version. Here every run takes the keys
  that received new events, rebuilds their whole history from the snapshot and all their events in event time, and
  replaces those keys in the table (incremental strategy delete+insert on the business key). Running it twice, or
  rebuilding from scratch, gives the same rows.

  Rules:
  - The snapshot row is version 1, valid from 1900-01-01 (it is the state as first loaded).
  - Events are ordered by event_ts, then event_id; duplicates were already removed in staging.
  - An update that does not change any tracked column does not open a new version.
  - A delete opens a final version flagged is_deleted, keeps the non-personal attributes of the previous version
    (so facts still resolve) and blanks the personal ones (right to erasure).
  - valid_to is exclusive; the current version has valid_to null and is_current true.
#}
{% macro scd2_history(key, snapshot, changes, tracked, pii=[]) %}

with changed_keys as (
    select distinct {{ key }} from {{ changes }}
    {% if is_incremental() %}
    where _loaded_at > (select coalesce(max(_source_loaded_at), '1900-01-01'::timestamp_ltz) from {{ this }})
    {% endif %}
),

timeline as (
    select {{ key }}, {{ tracked | join(', ') }}, '1900-01-01'::timestamp_ntz as valid_from,
           'snapshot' as change_source, null::varchar as event_id, false as is_deleted, _loaded_at
    from {{ snapshot }}
    {% if is_incremental() %} where {{ key }} in (select {{ key }} from changed_keys) {% endif %}
    union all
    select {{ key }}, {{ tracked | join(', ') }}, event_ts, 'cdc', event_id, op = 'D', _loaded_at
    from {{ changes }}
    {% if is_incremental() %} where {{ key }} in (select {{ key }} from changed_keys) {% endif %}
),

-- A delete carries only the key: take the attributes of the version before it, then blank personal data.
filled as (
    select
        {{ key }},
        {% for c in tracked %}
        {% if c in pii %}
        iff(is_deleted, null, {{ c }}) as {{ c }},
        {% else %}
        iff(is_deleted, lag({{ c }}) over (partition by {{ key }} order by valid_from, event_id nulls first), {{ c }})
            as {{ c }},
        {% endif %}
        {% endfor %}
        valid_from, change_source, event_id, is_deleted, _loaded_at
    from timeline
),

hashed as (
    select *,
           md5(concat_ws('|', {% for c in tracked %}coalesce({{ c }}::varchar, '~'), {% endfor %}is_deleted::varchar))
               as row_hash
    from filled
),

-- Drop events that change nothing tracked (same hash as the version before).
versions as (
    select * from hashed
    qualify row_hash is distinct from lag(row_hash) over (partition by {{ key }} order by valid_from, event_id nulls first)
)

select
    md5({{ key }}::varchar || '|' || valid_from::varchar || '|' || coalesce(event_id, 'snapshot')) as version_sk,
    {{ key }},
    {{ tracked | join(', ') }},
    valid_from,
    lead(valid_from) over (partition by {{ key }} order by valid_from, event_id nulls first) as valid_to,
    valid_to is null as is_current,
    is_deleted,
    row_number() over (partition by {{ key }} order by valid_from, event_id nulls first) as version_number,
    change_source,
    event_id,
    row_hash,
    max(_loaded_at) over (partition by {{ key }}) as _source_loaded_at
from versions

{% endmacro %}
