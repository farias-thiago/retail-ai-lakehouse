{#
  Every identity record the matcher can compare a loyalty sign-up with, normalized once.

  A customer contributes one record per known version (seed snapshot plus every CDC after-image), so a sign-up
  typed with an old address still finds its customer. Earlier sign-ups are records too, so a new person who signs
  up twice is linked to their first sign-up. `known_from` and `_loaded_at` say when a record became available; the
  candidate step only uses records available when the sign-up arrived, so a full rebuild decides like the daily run.
#}
with customer_versions as (
    select customer_key, null::varchar as event_id, given_name, middle_initial, surname, birthday, street_address,
           city, state, zip_code, country, '1900-01-01'::timestamp_ntz as known_from, _loaded_at, 'snapshot' as origin
    from {{ ref('stg_customer_snapshot') }}
    union all
    select customer_key, event_id, given_name, middle_initial, surname, birthday, street_address,
           city, state, zip_code, country, event_ts, _loaded_at, 'cdc'
    from {{ ref('stg_customer_changes') }}
    where op <> 'D'
),

records as (
    select 'C' || customer_key as target_id, customer_key, null::varchar as signup_id, event_id, given_name,
           middle_initial, surname, birthday, street_address, city, state, zip_code, country, known_from, _loaded_at,
           origin
    from customer_versions
    union all
    select signup_id, null, signup_id, null, given_name, middle_initial, surname, birthday, street_address,
           city, state, zip_code, country, signup_ts, _loaded_at, 'signup'
    from {{ ref('stg_loyalty_signups') }}
),

normalized as (
    select
        md5(target_id || '|' || coalesce(event_id, origin)) as record_id,
        *,
        lower(trim(given_name)) as given_n,
        lower(trim(surname)) as surname_n,
        upper(left(trim(middle_initial), 1)) as middle_n,
        lower(trim(street_address)) as street_n,
        upper(replace(zip_code, ' ', '')) as zip_n,
        regexp_substr(street_address, '[0-9]+') as house_no,
        soundex(lower(trim(given_name))) as sx_given,
        soundex(lower(trim(surname))) as sx_surname,
        year(birthday) as birth_year,
        -- The same date with day and month swapped, when that is a valid different date.
        iff(day(birthday) <= 12 and day(birthday) <> month(birthday),
            date_from_parts(year(birthday), day(birthday), month(birthday)), null) as birthday_swapped,
        -- concat_ws returns null when any part is null; array_construct_compact skips the missing parts.
        lower(array_to_string(array_construct_compact(given_name, middle_initial, surname), ' '))
            || ' | born ' || coalesce(birthday::varchar, 'unknown')
            || ' | ' || lower(array_to_string(array_construct_compact(street_address, city, state, zip_code), ', '))
            || ' | ' || coalesce(country, '')
            as record_text
    from records
)

select *, md5(record_text) as text_hash from normalized
