select
    product_key, product_code, product_name, manufacturer, brand, color, weight_unit, weight, cost, price,
    category_key, category_name, sub_category_key, trim(sub_category_name) as sub_category_name, _loaded_at
from {{ source('raw', 'product') }}
{{ first_delivery('product_key') }}
