{{ config(grants={'select': ['RETAIL_FABRIC_MIRROR']}, post_hook="{{ enable_change_tracking() }}") }}
{#
  One row per review, with what the pipeline learned from it: language, the order and product it is about (when
  the evidence was enough), and the customer and product versions valid on the review date.
#}
select
    i.review_id,
    i.review_ts,
    i.review_ts::date as review_date,
    i.customer_key,
    c.version_sk as customer_version_sk,
    i.rating,
    i.language,
    m.order_key,
    m.product_key,
    p.version_sk as product_version_sk,
    m.match_method,
    m.is_matched as is_product_matched,
    m.is_order_matched,
    i.aspects_grounded,
    i.aspects_extracted - i.aspects_grounded as aspects_dropped_ungrounded,
    i.had_ungrounded_reference
from {{ ref('ai_review_insights') }} i
join {{ ref('ai_review_matches') }} m using (review_id)
left join {{ ref('dim_customer') }} c
       on c.customer_key = i.customer_key
      and i.review_ts >= c.valid_from and (i.review_ts < c.valid_to or c.valid_to is null)
left join {{ ref('dim_product') }} p
       on p.product_key = m.product_key
      and i.review_ts >= p.valid_from and (i.review_ts < p.valid_to or p.valid_to is null)
where i.is_extracted
