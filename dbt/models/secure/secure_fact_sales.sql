{{ config(alias='fact_sales') }}
{# Order lines of the stores in the session's regions (GOVERNANCE.REGION_ACCESS). #}
select * from {{ ref('fact_sales') }} f where {{ store_visible('f.store_key') }}
