select
    store_key, store_code, geo_area_key, country_code, country_name, state, open_date, close_date, description,
    square_meters, nullif(status, '') as status, _loaded_at
from {{ source('raw', 'store') }}
{{ first_delivery('store_key') }}
