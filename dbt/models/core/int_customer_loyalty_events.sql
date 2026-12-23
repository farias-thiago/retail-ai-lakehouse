{#
  Loyalty enrollment as a change feed for dim_customer: each sign-up linked to a customer opens a version that turns
  on loyalty membership (and records the latest sign-up email), keeping every other attribute of that time.
  _loaded_at is the resolution time, so a sign-up resolved in a later run still reaches the dimension.
#}
{{ config(materialized='view') }}

select golden_customer_key as customer_key,
       signup_ts as event_ts,
       signup_id as event_id,
       true as is_loyalty_member,
       min(signup_ts) over (partition by golden_customer_key) as loyalty_since,
       email as loyalty_email,
       resolved_at as _loaded_at,
       founds_customer
from {{ ref('ai_signup_resolution') }}
qualify not founds_customer
