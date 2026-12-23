{#
  One row per review with the extracted fields that passed grounding. An order number or product mention that does
  not appear in the text is treated as not given (null), and counted, rather than trusted.
#}
with extracted as (
    select
        r.review_id, r.review_ts, r.customer_key, r.rating, r.review_text,
        e.extracted:language::varchar as language,
        nullif(trim(e.extracted:order_number::varchar), '') as order_number_raw,
        nullif(trim(e.extracted:product_mention::varchar), '') as product_mention_raw,
        e.extraction_key is not null as is_extracted,
        e.extraction_key
    from {{ ref('stg_reviews') }} r
    left join {{ ref('ai_review_extractions') }} e
      on e.extraction_key = md5(r.review_text || '|{{ review_extract_prompt_version() }}|{{ var("review_extract_model") }}')
),

aspects as (
    select review_id, count(*) as aspects_extracted, count_if(grounded) as aspects_grounded
    from {{ ref('ai_review_aspects') }}
    group by review_id
)

select
    e.review_id, e.review_ts, e.customer_key, e.rating, e.review_text, e.language, e.is_extracted, e.extraction_key,
    -- An order number must stand alone in the text: "125" inside the model code "E125" is not an order number.
    iff(regexp_like(e.review_text,
                    '.*(^|[^0-9A-Za-z])' || regexp_replace(e.order_number_raw, '[^0-9]', '') || '([^0-9A-Za-z]|$).*', 's')
        and regexp_replace(e.order_number_raw, '[^0-9]', '') <> '',
        try_to_number(regexp_replace(e.order_number_raw, '[^0-9]', '')), null) as order_number,
    iff(contains({{ norm_text('e.review_text') }}, {{ norm_text('e.product_mention_raw') }}), e.product_mention_raw, null)
        as product_mention,
    (e.order_number_raw is not null and order_number is null)
        or (e.product_mention_raw is not null and product_mention is null) as had_ungrounded_reference,
    coalesce(a.aspects_extracted, 0) as aspects_extracted,
    coalesce(a.aspects_grounded, 0) as aspects_grounded
from extracted e
left join aspects a using (review_id)
