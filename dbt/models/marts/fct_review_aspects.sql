{{ config(grants={'select': ['RETAIL_FABRIC_MIRROR']}, post_hook="{{ enable_change_tracking() }}") }}
{#
  One row per grounded aspect opinion (an aspect whose evidence was not found in the text is left out).
#}
select
    r.review_id,
    r.review_date,
    r.customer_key,
    r.product_key,
    r.product_version_sk,
    r.language,
    r.rating,
    a.aspect,
    a.sentiment,
    iff(a.sentiment = 'positive', 1, -1) as sentiment_score,
    a.evidence
from {{ ref('fct_reviews') }} r
join {{ ref('ai_review_aspects') }} a using (review_id)
where a.grounded
