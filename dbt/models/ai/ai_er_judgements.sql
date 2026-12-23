{#
  The LLM judge, only for candidate pairs in the ambiguous score band.

  Cache: one row per judgement_key (both record texts + prompt version + model). A pair already judged is never sent
  again, and full_refresh=false keeps a rebuild from paying for (and re-rolling) answers we already have.
  Cost cap: at most er_llm_max_calls_per_run new calls per run; sign-ups whose pairs are still waiting are resolved
  by a later run. Token counts come back with every answer and feed OPS.LLM_CALLS.
#}
{{ config(materialized='incremental', unique_key='judgement_key', full_refresh=false) }}

with todo as (
    select judgement_key, any_value(signup_text) as signup_text, any_value(candidate_text) as candidate_text,
           any_value(customers_with_name) as customers_with_name
    from {{ ref('ai_er_candidates') }}
    where needs_judgement
    {% if var('er_judge_signups_before', none) %}
      -- Prompt development: judge only the dev period, so the test period stays unseen.
      and signup_ts < '{{ var("er_judge_signups_before") }}'
    {% endif %}
    {% if is_incremental() %} and judgement_key not in (select judgement_key from {{ this }}) {% endif %}
    group by judgement_key
    order by judgement_key
    limit {{ var('er_llm_max_calls_per_run') }}
),

called as (
    select *,
        ai_complete(
            model => '{{ var("er_judge_model") }}',
            prompt => {{ er_judge_prompt('signup_text', 'candidate_text', 'customers_with_name') }},
            model_parameters => {'temperature': 0, 'max_tokens': 200},
            response_format => {{ er_judge_schema() }},
            show_details => true
        ) as response
    from todo
)

select
    judgement_key,
    '{{ er_judge_prompt_version() }}' as prompt_version,
    '{{ var("er_judge_model") }}' as model,
    response:structured_output[0]:raw_message:same_person::boolean as same_person,
    response:structured_output[0]:raw_message:confidence::float as confidence,
    response:structured_output[0]:raw_message:reason::varchar as reason,
    response:usage:prompt_tokens::int as prompt_tokens,
    response:usage:completion_tokens::int as completion_tokens,
    current_timestamp() as called_at
from called
