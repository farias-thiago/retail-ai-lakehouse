{#
  The starting row of every golden customer: the seed customers (not loyalty members yet, valid from 1900) plus the
  people entity resolution found to be new, who start on their first sign-up with what they typed in the form.
#}
{{ config(materialized='view') }}

select customer_key, geo_area_key, customer_since, customer_until, continent, gender, title, given_name,
       middle_initial, surname, street_address, city, state, state_full, zip_code, country, country_full, birthday,
       occupation, company, vehicle, latitude, longitude,
       false as is_loyalty_member, null::timestamp_ntz as loyalty_since, null::varchar as loyalty_email,
       '1900-01-01'::timestamp_ntz as valid_from, _loaded_at
from {{ ref('stg_customer_snapshot') }}

union all

select r.golden_customer_key, null, r.signup_ts::date, null, null, null, null, s.given_name,
       s.middle_initial, s.surname, s.street_address, s.city, s.state, null, s.zip_code, s.country, null, s.birthday,
       null, null, null, null, null,
       true, r.signup_ts, r.email,
       r.signup_ts, r.resolved_at
from {{ ref('ai_signup_resolution') }} r
join {{ ref('stg_loyalty_signups') }} s using (signup_id)
where r.founds_customer
