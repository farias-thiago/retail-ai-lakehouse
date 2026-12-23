{#
  LLM extraction per review text, cached by text + prompt version + model (never re-paid by a full refresh), with a
  per-run cap. The raw answer is kept; grounding and parsing happen downstream, so a stricter check never needs a
  new call.
#}
{{ config(materialized='incremental', unique_key='extraction_key', full_refresh=false) }}

with todo as (
    select extraction_key, any_value(review_text) as review_text
    from (
        select md5(review_text || '|{{ review_extract_prompt_version() }}|{{ var("review_extract_model") }}')
                   as extraction_key,
               review_text, review_ts
        from {{ ref('stg_reviews') }}
        {% if var('review_extract_before', none) %}
        where review_ts < '{{ var("review_extract_before") }}'  -- prompt development on the dev period only
        {% endif %}
    )
    {% if is_incremental() %} where extraction_key not in (select extraction_key from {{ this }}) {% endif %}
    group by extraction_key
    order by extraction_key
    limit {{ var('review_llm_max_calls_per_run') }}
),

called as (
    select *,
        ai_complete(
            model => '{{ var("review_extract_model") }}',
            prompt => {{ review_extract_prompt('review_text') }},
            model_parameters => {'temperature': 0, 'max_tokens': 600},
            response_format => {{ review_extract_schema() }},
            show_details => true
        ) as response
    from todo
)

select
    extraction_key,
    '{{ review_extract_prompt_version() }}' as prompt_version,
    '{{ var("review_extract_model") }}' as model,
    response:structured_output[0]:raw_message as extracted,
    response:usage:prompt_tokens::int as prompt_tokens,
    response:usage:completion_tokens::int as completion_tokens,
    current_timestamp() as called_at
from called
