select signup_id, signup_ts, given_name, middle_initial, surname, birthday, street_address, city, state, zip_code,
       country, email, _loaded_at
from {{ source('raw', 'loyalty_signups') }}
{{ first_delivery('signup_id') }}
