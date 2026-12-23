{#
  One row per order line, resolved to the dimension versions valid on the order date (point in time).

  Incremental and late-arrival safe: a run rewrites the lines of new orders and also every line whose customer,
  product or store history was rebuilt in the same run (a late change can move the version an old order points to).
  _resolved_through is the newest load time this row has seen; it is the watermark for the next run.
#}
{{ config(materialized='incremental', grants={'select': ['RETAIL_FABRIC_MIRROR']},
          post_hook="{{ enable_change_tracking() }}", unique_key=['order_key', 'line_number'], incremental_strategy='delete+insert',
          cluster_by=['order_date']) }}

{% if is_incremental() %}
{% set watermark %}(select max(_resolved_through) from {{ this }}){% endset %}
{% endif %}

with orders as (
    select o.*, r.line_number, r.product_key, r.quantity, r.unit_price, r.net_price, r.unit_cost,
           greatest(o._loaded_at, r._loaded_at) as _line_loaded_at
    from {{ ref('stg_orders') }} o
    join {{ ref('stg_order_rows') }} r using (order_key)
    {% if is_incremental() %}
    where greatest(o._loaded_at, r._loaded_at) > {{ watermark }}
       or o.customer_key in (select customer_key from {{ ref('dim_customer') }} where _source_loaded_at > {{ watermark }})
       or o.store_key in (select store_key from {{ ref('dim_store') }} where _source_loaded_at > {{ watermark }})
       or r.product_key in (select product_key from {{ ref('dim_product') }} where _source_loaded_at > {{ watermark }})
    {% endif %}
),

fx as (
    select rate_date, to_currency, rate from {{ ref('stg_currency_exchange') }} where from_currency = 'USD'
)

select
    o.order_key,
    o.line_number,
    o.order_date,
    o.delivery_date,
    o.customer_key,
    c.version_sk as customer_version_sk,
    o.store_key,
    s.version_sk as store_version_sk,
    o.product_key,
    p.version_sk as product_version_sk,
    o.quantity,
    o.unit_price,
    o.net_price,
    o.unit_cost,
    o.quantity * o.net_price as net_amount_usd,
    o.quantity * o.unit_cost as cost_amount_usd,
    o.currency_code,
    fx.rate as usd_to_local_rate,
    o.quantity * o.net_price * fx.rate as net_amount_local,
    greatest(o._line_loaded_at, c._source_loaded_at, s._source_loaded_at, p._source_loaded_at) as _resolved_through
from orders o
left join {{ ref('dim_customer') }} c
       on c.customer_key = o.customer_key
      and o.order_date >= c.valid_from and (o.order_date < c.valid_to or c.valid_to is null)
left join {{ ref('dim_store') }} s
       on s.store_key = o.store_key
      and o.order_date >= s.valid_from and (o.order_date < s.valid_to or s.valid_to is null)
left join {{ ref('dim_product') }} p
       on p.product_key = o.product_key
      and o.order_date >= p.valid_from and (o.order_date < p.valid_to or p.valid_to is null)
left join fx on fx.rate_date = o.order_date and fx.to_currency = o.currency_code
