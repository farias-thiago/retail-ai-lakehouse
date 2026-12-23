{#
  One row per aspect the LLM extracted, with its grounding: the evidence must appear in the review text
  (ignoring case and whitespace runs). Ungrounded aspects are kept here for the audit and dropped from the marts.
#}
select
    r.review_id,
    a.value:aspect::varchar as aspect,
    a.value:sentiment::varchar as sentiment,
    a.value:evidence::varchar as evidence,
    a.value:evidence::varchar <> ''
        and contains({{ norm_text('r.review_text') }}, {{ norm_text('a.value:evidence::varchar') }})
        as grounded
from {{ ref('stg_reviews') }} r
join {{ ref('ai_review_extractions') }} e
  on e.extraction_key = md5(r.review_text || '|{{ review_extract_prompt_version() }}|{{ var("review_extract_model") }}')
, lateral flatten(input => e.extracted:aspects) a
qualify row_number() over (partition by r.review_id, aspect order by a.index) = 1
