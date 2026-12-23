select
    event_id, op, event_ts, store_key, store_code, geo_area_key, country_code, country_name, state, open_date,
    close_date, description, square_meters, nullif(status, '') as status, _loaded_at
from {{ source('raw', 'store_changes') }}
{{ first_delivery('event_id') }}
