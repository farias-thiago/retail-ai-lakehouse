{#
  One decision per loyalty sign-up: which golden customer it belongs to.

  A sign-up links to its best accepted candidate: a score at or above er_auto_match_score, or a pair in the judge
  band that the judge called the same person. The candidate is a customer (link to it) or an earlier sign-up (take
  that sign-up's golden customer, following chains). No accepted candidate: a new golden customer, numbered from
  100,000,000 so it can never collide with a source customer key.
  Decisions are final: a sign-up resolved by one run is not revisited, so history does not change under the reports.
  A sign-up waits while any of its judge-band pairs has no answer yet (the per-run LLM cap).
#}
{{ config(materialized='incremental', unique_key='signup_id', incremental_strategy='delete+insert') }}

with pending as (
    select signup_id, signup_ts, email, _loaded_at
    from {{ ref('stg_loyalty_signups') }}
    {% if is_incremental() %} where signup_id not in (select signup_id from {{ this }}) {% endif %}
),

candidates as (
    select c.*, j.same_person, j.confidence, j.reason
    from {{ ref('ai_er_candidates') }} c
    left join {{ ref('ai_er_judgements') }} j using (judgement_key)
    where c.signup_id in (select signup_id from pending)
),

waiting as (
    select distinct signup_id from candidates where needs_judgement and same_person is null
),

accepted as (
    select signup_id, target_id, target_customer_key, match_score,
           iff(auto_match, 'auto_match', 'judge_match') as decision, confidence, reason
    from candidates
    where auto_match or (needs_judgement and same_person)
    qualify row_number() over (partition by signup_id order by match_score desc, target_id) = 1
),

links as (
    select r.signup_id, r.signup_ts, r.email, r._loaded_at, a.target_id, a.target_customer_key,
           coalesce(a.decision, 'new_customer') as decision, a.match_score, a.confidence, a.reason
    from pending r
    left join accepted a using (signup_id)
    where r.signup_id not in (select signup_id from waiting)
),

-- Sign-ups whose golden customer is known without following a chain (Snowflake allows one anchor branch).
anchors as (
    {% if is_incremental() %}
    select signup_id, golden_customer_key from {{ this }}
    union all
    {% endif %}
    select signup_id, coalesce(target_customer_key, 100000000 + substr(signup_id, 2)::int)
    from links where target_id is null or target_customer_key is not null
),

resolved (signup_id, golden_customer_key) as (
    select signup_id, golden_customer_key from anchors
    union all
    select l.signup_id, r.golden_customer_key
    from links l join resolved r on r.signup_id = l.target_id
)

select l.signup_id, l.signup_ts, l.email, l.decision, l.target_id, l.match_score, l.confidence, l.reason,
       r.golden_customer_key, l.decision = 'new_customer' as founds_customer,
       current_timestamp() as resolved_at, l._loaded_at as _signup_loaded_at
from links l
join resolved r using (signup_id)
