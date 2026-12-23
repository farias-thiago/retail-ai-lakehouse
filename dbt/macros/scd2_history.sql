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

  Extra feeds (optional): a feed owns some columns and carries only those (the loyalty enrollment feed owns the
  loyalty columns and knows nothing about addresses). Each column takes its value from the latest row that supplies
  it: the snapshot supplies every column, the change feed supplies `tracked`, each feed supplies its own columns.
  A snapshot row can start later than 1900 (`snapshot_valid_from`), for keys that are born after the seed load.
#}
{% macro scd2_history(key, snapshot, changes, tracked, pii=[], feeds=[], snapshot_valid_from=none) %}
{%- set feed_cols = [] -%}
{%- set group_of = {} -%}
{%- for c in tracked %}{% do group_of.update({c: 'grp_tracked'}) %}{% endfor -%}
{%- for f in feeds %}{% set feed_no = loop.index %}{% for c in f.columns %}
{%- do feed_cols.append(c) %}{% do group_of.update({c: 'grp_feed_' ~ feed_no}) -%}
{% endfor %}{% endfor -%}
{%- set all_cols = tracked + feed_cols -%}
{%- set event_order = 'valid_from, event_id nulls first' -%}
{%- set watermark -%}
(select coalesce(max(_source_loaded_at), '1900-01-01'::timestamp_ltz) from {{ this }})
{%- endset %}

with changed_keys as (
    select {{ key }} from {{ changes }}
    {% if is_incremental() %} where _loaded_at > {{ watermark }} {% endif %}
    {% for f in feeds %}
    union
    select {{ key }} from {{ f.model }}
    {% if is_incremental() %} where _loaded_at > {{ watermark }} {% endif %}
    {% endfor %}
    {% if snapshot_valid_from %}
    union
    select {{ key }} from {{ snapshot }}
    {% if is_incremental() %} where _loaded_at > {{ watermark }} {% endif %}
    {% endif %}
),

timeline as (
    select {{ key }}, {{ all_cols | join(', ') }},
           {{ snapshot_valid_from or "'1900-01-01'::timestamp_ntz" }} as valid_from,
           'snapshot' as change_source, null::varchar as event_id, false as is_deleted, _loaded_at
    from {{ snapshot }}
    {% if is_incremental() %} where {{ key }} in (select {{ key }} from changed_keys) {% endif %}
    union all
    select {{ key }}, {{ tracked | join(', ') }},
           {% for c in feed_cols %}null as {{ c }}, {% endfor %}
           event_ts, 'cdc', event_id, op = 'D', _loaded_at
    from {{ changes }}
    {% if is_incremental() %} where {{ key }} in (select {{ key }} from changed_keys) {% endif %}
    {% for f in feeds %}
    union all
    select {{ key }},
           {% for c in tracked %}null as {{ c }}, {% endfor %}
           {% for c in feed_cols %}{{ c if c in f.columns else 'null' }} as {{ c }}, {% endfor %}
           event_ts, '{{ f.source }}', event_id, false, _loaded_at
    from {{ f.model }}
    {% if is_incremental() %} where {{ key }} in (select {{ key }} from changed_keys) {% endif %}
    {% endfor %}
),

-- Each running count marks the latest row that supplies a group of columns (a delete supplies nothing).
grouped as (
    select *,
           count_if(change_source in ('snapshot', 'cdc') and not is_deleted)
               over (partition by {{ key }} order by {{ event_order }} rows unbounded preceding) as grp_tracked
           {% for f in feeds %},
           count_if(change_source in ('snapshot', '{{ f.source }}'))
               over (partition by {{ key }} order by {{ event_order }} rows unbounded preceding) as grp_feed_{{ loop.index }}
           {% endfor %}
    from timeline
),

-- Carry each column from its latest supplier; a delete blanks personal data (right to erasure).
filled as (
    select
        {{ key }},
        {% for c in all_cols %}
        {%- set carried = 'first_value(' ~ c ~ ') over (partition by ' ~ key ~ ', ' ~ group_of[c] ~ ' order by ' ~ event_order ~ ')' -%}
        {% if c in pii %}iff(is_deleted, null, {{ carried }}){% else %}{{ carried }}{% endif %} as {{ c }},
        {% endfor %}
        valid_from, change_source, event_id, is_deleted, _loaded_at
    from grouped
),

hashed as (
    select *,
           md5(concat_ws('|', {% for c in all_cols %}coalesce({{ c }}::varchar, '~'), {% endfor %}is_deleted::varchar))
               as row_hash
    from filled
),

-- Drop events that change nothing tracked (same hash as the version before).
versions as (
    select * from hashed
    qualify row_hash is distinct from lag(row_hash) over (partition by {{ key }} order by {{ event_order }})
)

select
    md5({{ key }}::varchar || '|' || valid_from::varchar || '|' || coalesce(event_id, 'snapshot')) as version_sk,
    {{ key }},
    {{ all_cols | join(', ') }},
    valid_from,
    lead(valid_from) over (partition by {{ key }} order by {{ event_order }}) as valid_to,
    valid_to is null as is_current,
    is_deleted,
    row_number() over (partition by {{ key }} order by {{ event_order }}) as version_number,
    change_source,
    event_id,
    row_hash,
    max(_loaded_at) over (partition by {{ key }}) as _source_loaded_at
from versions

{% endmacro %}
