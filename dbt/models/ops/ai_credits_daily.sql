{# Cortex AI credits per day, function and model, from ACCOUNT_USAGE (lags by up to a few hours). #}
select usage_time::date as usage_date, function_name, nullif(model_name, '') as model_name,
       sum(tokens) as tokens, sum(token_credits) as credits
from snowflake.account_usage.cortex_aisql_usage_history
group by 1, 2, 3
