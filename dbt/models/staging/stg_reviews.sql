select review_id, review_ts, customer_key, rating, review_text, _loaded_at
from {{ source('raw', 'reviews') }}
{{ first_delivery('review_id') }}
