{#
  Cost guardrail for AI functions. Warehouse resource monitors do not see Cortex AI credits, so every dbt run starts
  by summing the account's AI credits over the last 30 days and refuses to run when they exceed the budget.
  ACCOUNT_USAGE lags by up to a few hours, which is why the per-run call caps (er_llm_max_calls_per_run,
  review_llm_max_calls_per_run) stay in place as the first line of defence.
#}
{% macro assert_ai_budget() %}
    {%- if execute and flags.WHICH in ('run', 'build') -%}
        {%- set q -%}
            select coalesce(sum(token_credits), 0)
            from snowflake.account_usage.cortex_aisql_usage_history
            where usage_time >= dateadd(day, -30, current_timestamp())
        {%- endset -%}
        {%- set used = run_query(q).columns[0].values()[0] | float -%}
        {%- set budget = var('ai_credit_budget_30d') | float -%}
        {{ log('AI credits used in the last 30 days: ' ~ (used | round(2)) ~ ' of ' ~ budget, info=true) }}
        {%- if used > budget -%}
            {{ exceptions.raise_compiler_error('AI credit budget exceeded: ' ~ used ~ ' > ' ~ budget ~ ' credits in 30 days') }}
        {%- endif -%}
    {%- endif -%}
{% endmacro %}
