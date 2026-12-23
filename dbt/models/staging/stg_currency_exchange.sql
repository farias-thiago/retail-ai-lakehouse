select date::date as rate_date, from_currency, to_currency, exchange as rate
from {{ source('raw', 'currency_exchange') }}
