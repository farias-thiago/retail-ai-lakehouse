{{ config(alias='dim_product') }}
select * from {{ ref('dim_product') }}
