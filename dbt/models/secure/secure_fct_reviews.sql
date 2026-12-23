{{ config(alias='fct_reviews') }}
select * from {{ ref('fct_reviews') }}
