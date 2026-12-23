{#
  Which order line a review is about. The review comes from a known customer account but names no order line, so
  the candidates are that customer's order lines delivered in the window before the review. Evidence, strongest first:
    order_number     a grounded order number that belongs to the customer narrows to that order
    product_mention  the grounded product name, or brand + model, picks the line (exact containment scores 100,
                     otherwise Jaro-Winkler on the name)
    only_candidate   no usable reference, but the customer has a single product in the window
  An order number that leaves several products in play matches the order but not the product (order_only).
  Anything else stays unmatched: a guess would put the review on the wrong product.
#}
with lines as (
    select o.customer_key, o.order_key, o.delivery_date, r.product_key, p.product_name, p.brand,
           regexp_substr(p.product_name, '\\b[A-Z]{1,2}[0-9]{2,4}\\b') as model_code
    from {{ ref('stg_orders') }} o
    join {{ ref('stg_order_rows') }} r using (order_key)
    join {{ ref('stg_product_snapshot') }} p using (product_key)
),

candidates as (
    select i.review_id, i.order_number, i.product_mention, l.order_key, l.product_key, l.delivery_date,
           case
               when i.product_mention is null then null
               when contains({{ norm_text('l.product_name') }}, {{ norm_text('i.product_mention') }}) then 100
               when {{ norm_text('i.product_mention') }} = {{ norm_text("l.brand || ' ' || l.model_code") }} then 100
               else jarowinkler_similarity({{ norm_text('i.product_mention') }}, {{ norm_text('l.product_name') }})
           end as mention_sim
    from {{ ref('ai_review_insights') }} i
    join lines l
      on l.customer_key = i.customer_key
     and l.delivery_date between dateadd(day, -{{ var('review_match_window_days') }}, i.review_ts::date)
                             and i.review_ts::date
),

-- A grounded order number that is one of the customer's orders in the window narrows the candidates to it.
narrowed as (
    select c.*,
           count_if(c.order_key = c.order_number) over (partition by c.review_id) > 0 as order_found
    from candidates c
    qualify not order_found or c.order_key = c.order_number
),

with_best as (
    select *,
           count(distinct product_key) over (partition by review_id) as products_in_play,
           max(mention_sim) over (partition by review_id) as best_sim
    from narrowed
),

ranked as (
    select *,
           count(distinct iff(mention_sim = best_sim, product_key, null)) over (partition by review_id)
               as products_at_best,
           row_number() over (partition by review_id order by mention_sim desc nulls last, delivery_date desc,
                                                       order_key desc) as rn
    from with_best
),

decided as (
    select review_id, order_key, product_key, mention_sim, order_found,
           case
               when order_found and products_in_play = 1 then 'order_number'
               when best_sim >= 90 and products_at_best = 1 then iff(order_found, 'order_number+product', 'product_mention')
               when products_in_play = 1 then 'only_candidate'
           end as match_method,
           products_in_play
    from ranked
    where rn = 1
)

select i.review_id,
       d.match_method is not null as is_matched,
       d.match_method is not null or d.order_found as is_order_matched,
       iff(d.match_method is not null or d.order_found, d.order_key, null) as order_key,
       iff(d.match_method is not null, d.product_key, null) as product_key,
       coalesce(d.match_method, iff(d.order_found, 'order_only', null),
                iff(d.review_id is null, 'no_candidate_lines', 'ambiguous')) as match_method,
       d.mention_sim,
       coalesce(d.products_in_play, 0) as products_in_play
from {{ ref('ai_review_insights') }} i
left join decided d using (review_id)
