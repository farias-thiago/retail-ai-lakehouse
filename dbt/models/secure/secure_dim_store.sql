{{ config(alias='dim_store') }}
select * from {{ ref('dim_store') }} s where {{ store_visible('s.store_key') }}
