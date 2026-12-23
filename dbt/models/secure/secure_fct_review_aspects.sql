{{ config(alias='fct_review_aspects') }}
select * from {{ ref('fct_review_aspects') }}
