{#
  Candidate pairs for each new loyalty sign-up, with comparison features and a match score.

  Blocking (always within the same country; each pass is an equi-join, so no pass scans the whole country):
    surname_year   same surname sound (Soundex) and birth year
    swapped_names  given and surname sounds swapped
    birthday       same birthday, or the same date with day and month swapped
    address        same postcode and house number
    names          same given name and surname sounds
    embedding      the k nearest records by embedding similarity (catches what the sounds miss, like nicknames)
  A pair is kept only if the record was available when the sign-up arrived and the customer was not erased by then.
  The best-scoring record of each target (customer or earlier sign-up) stands for it.
#}
{{ config(materialized='incremental', unique_key=['signup_id', 'target_id'], incremental_strategy='delete+insert') }}

with signups as (
    select r.*, e.embedding
    from {{ ref('ai_identity_records') }} r
    join {{ ref('ai_record_embeddings') }} e using (text_hash)
    where r.origin = 'signup'
    {% if is_incremental() %}
      and r._loaded_at > (select coalesce(max(_signup_loaded_at), '1900-01-01'::timestamp_ltz) from {{ this }})
    {% endif %}
),

records as (
    select r.*, e.embedding
    from {{ ref('ai_identity_records') }} r
    join {{ ref('ai_record_embeddings') }} e using (text_hash)
),

{% set available %}
    c.target_id <> s.target_id and c.known_from <= s.known_from and c._loaded_at <= s._loaded_at
    and not (c.origin = 'signup' and c.known_from >= s.known_from)
{% endset %}

blocked as (
    select s.record_id as s_id, c.record_id as c_id, 'surname_year' as block from signups s
    join records c on c.country = s.country and c.sx_surname = s.sx_surname and c.birth_year = s.birth_year
    where {{ available }}
    union all
    select s.record_id, c.record_id, 'swapped_names' from signups s
    join records c on c.country = s.country and c.sx_surname = s.sx_given and c.sx_given = s.sx_surname
    where {{ available }}
    union all
    select s.record_id, c.record_id, 'birthday' from signups s
    join records c on c.country = s.country and c.birthday = s.birthday
    where {{ available }}
    union all
    select s.record_id, c.record_id, 'birthday' from signups s
    join records c on c.country = s.country and c.birthday = s.birthday_swapped
    where {{ available }}
    union all
    select s.record_id, c.record_id, 'address' from signups s
    join records c on c.country = s.country and c.zip_n = s.zip_n and c.house_no = s.house_no
    where {{ available }}
    union all
    select s.record_id, c.record_id, 'names' from signups s
    join records c on c.country = s.country and c.sx_surname = s.sx_surname and c.sx_given = s.sx_given
    where {{ available }}
    union all
    select s_id, c_id, 'embedding' from (
        select s.record_id as s_id, c.record_id as c_id
        from signups s
        join records c on c.country = s.country
        where {{ available }}
        qualify row_number() over (
            partition by s.record_id order by vector_cosine_similarity(s.embedding, c.embedding) desc) <= {{ var('er_embedding_top_k') }}
    )
),

pairs as (
    select s_id, c_id, array_agg(distinct block) within group (order by block) as blocks
    from blocked
    group by s_id, c_id
),

-- How common each full name is among customers of a country: a rare name shared by two records is strong evidence,
-- a common one is not (term-frequency adjustment). Given to the judge, not used in the score.
name_frequency as (
    select country, given_n, surname_n, count(distinct customer_key) as customers_with_name
    from {{ ref('ai_identity_records') }}
    where origin = 'snapshot'
    group by 1, 2, 3
),

erasures as (
    select customer_key, event_ts, _loaded_at from {{ ref('stg_customer_changes') }} where op = 'D'
),

compared as (
    select
        s.signup_id,
        s.known_from as signup_ts,
        s._loaded_at as _signup_loaded_at,
        c.target_id,
        c.customer_key as target_customer_key,
        c.origin as target_origin,
        p.blocks,
        s.record_text as signup_text,
        c.record_text as candidate_text,
        coalesce(nf.customers_with_name, 0) as customers_with_name,
        -- Names: compare both ways round and keep the better orientation (swapped first and last name).
        jarowinkler_similarity(s.given_n, c.given_n) + jarowinkler_similarity(s.surname_n, c.surname_n)
            as straight_sim,
        jarowinkler_similarity(s.given_n, c.surname_n) + jarowinkler_similarity(s.surname_n, c.given_n)
            as swapped_sim,
        iff(swapped_sim > straight_sim, jarowinkler_similarity(s.surname_n, c.given_n),
            jarowinkler_similarity(s.surname_n, c.surname_n)) as surname_sim,
        iff(swapped_sim > straight_sim, jarowinkler_similarity(s.given_n, c.surname_n),
            jarowinkler_similarity(s.given_n, c.given_n)) as given_sim,
        swapped_sim > straight_sim as names_swapped,
        case
            when s.birthday is null or c.birthday is null then 'missing'
            when s.birthday = c.birthday then 'exact'
            when s.birthday_swapped = c.birthday then 'day_month_swapped'
            else 'differs'
        end as birthday_match,
        s.middle_n is not null and c.middle_n is not null and s.middle_n <> c.middle_n as middle_conflict,
        coalesce(s.zip_n = c.zip_n, false) as zip_equal,
        coalesce(s.house_no = c.house_no, false) as house_equal,
        jarowinkler_similarity(s.street_n, c.street_n) as street_sim,
        vector_cosine_similarity(s.embedding, c.embedding) as embedding_sim,
        -- Exact keys, for the rules-only baseline.
        (s.given_n = c.given_n and s.surname_n = c.surname_n and s.birthday = c.birthday)
            or (s.surname_n = c.surname_n and s.birthday = c.birthday and s.zip_n = c.zip_n) as exact_key_match
    from pairs p
    join signups s on s.record_id = p.s_id
    join records c on c.record_id = p.c_id
    left join name_frequency nf
           on nf.country = c.country and nf.given_n = c.given_n and nf.surname_n = c.surname_n
    left join erasures d
           on d.customer_key = c.customer_key and d.event_ts <= s.known_from and d._loaded_at <= s._loaded_at
    where d.customer_key is null
),

scored as (
    select *,
        round(
            4.0 * surname_sim / 100 + 2.5 * given_sim / 100
            + decode(birthday_match, 'exact', 3, 'day_month_swapped', 2, 'missing', 0, -4)
            + iff(zip_equal, 1, 0) + iff(house_equal, 1, 0) + iff(street_sim >= 90, 1, 0)
            - iff(middle_conflict, 1, 0),
        3) as match_score
    from compared
    qualify row_number() over (partition by signup_id, target_id order by match_score desc, candidate_text) = 1
)

select *,
    row_number() over (partition by signup_id order by match_score desc, target_id) as candidate_rank,
    match_score >= {{ var('er_auto_match_score') }} as auto_match,
    match_score >= {{ var('er_judge_min_score') }} and match_score < {{ var('er_auto_match_score') }}
        and candidate_rank <= {{ var('er_judge_top_n') }} as needs_judgement,
    md5(signup_text || '|' || candidate_text || '|' || customers_with_name
        || '|{{ er_judge_prompt_version() }}|{{ var("er_judge_model") }}')
        as judgement_key
from scored
