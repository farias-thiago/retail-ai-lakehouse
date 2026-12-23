{#
  Every LLM call the pipeline made, one row per call, for cost tracking. New use cases add a union branch.
#}
select 'entity_resolution' as use_case, judgement_key as call_key, prompt_version, model,
       prompt_tokens, completion_tokens, called_at
from {{ ref('ai_er_judgements') }}
union all
select 'review_extraction', extraction_key, prompt_version, model, prompt_tokens, completion_tokens, called_at
from {{ ref('ai_review_extractions') }}
