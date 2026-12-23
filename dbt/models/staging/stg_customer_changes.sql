select
    event_id, op, event_ts, customer_key, geo_area_key, start_dt as customer_since, end_dt as customer_until,
    continent, gender, title, given_name, middle_initial, surname, street_address, city, state, state_full,
    zip_code, country, country_full, birthday::date as birthday, occupation, company, vehicle, latitude, longitude,
    _loaded_at
from {{ source('raw', 'customer_changes') }}
{{ first_delivery('event_id') }}
