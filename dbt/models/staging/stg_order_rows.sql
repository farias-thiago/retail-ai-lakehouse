select order_key, row_number as line_number, product_key, quantity, unit_price, net_price, unit_cost, _loaded_at
from {{ source('raw', 'order_rows') }}
{{ first_delivery('order_key, row_number') }}
