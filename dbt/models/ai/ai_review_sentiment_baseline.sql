{#
  Baseline for the eval: Cortex AI_SENTIMENT with the five aspects as categories, one call per review text, cached.
#}
{{ config(materialized='incremental', unique_key='text_hash', full_refresh=false) }}

with todo as (
    select md5(review_text) as text_hash, any_value(review_text) as review_text
    from {{ ref('stg_reviews') }}
    group by 1
)

select text_hash,
       ai_sentiment(review_text, ['quality', 'delivery', 'price', 'packaging', 'support']) as sentiment,
       current_timestamp() as called_at
from todo
{% if is_incremental() %} where text_hash not in (select text_hash from {{ this }}) {% endif %}
