{{ config(grants={'select': ['RETAIL_FABRIC_MIRROR']}, post_hook="{{ enable_change_tracking() }}") }}
{#
  The customer dimension Microsoft Fabric mirrors: every column of dim_customer except the ones with meta.pii, plus
  an age band derived from the birth date (the birth date itself does not leave Snowflake).
#}
select
    {{ public_columns('dim_customer') }},
    case
        when birthday is null then 'unknown'
        when datediff(year, birthday, coalesce(valid_to, current_date())) < 25 then 'under 25'
        when datediff(year, birthday, coalesce(valid_to, current_date())) < 40 then '25-39'
        when datediff(year, birthday, coalesce(valid_to, current_date())) < 55 then '40-54'
        when datediff(year, birthday, coalesce(valid_to, current_date())) < 70 then '55-69'
        else '70+'
    end as age_band
from {{ ref('dim_customer') }}
