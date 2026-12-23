select order_key, customer_key, store_key, dt::date as order_date, delivery_date::date as delivery_date,
       currency_code, _loaded_at
from {{ source('raw', 'orders') }}
{{ first_delivery('order_key') }}
