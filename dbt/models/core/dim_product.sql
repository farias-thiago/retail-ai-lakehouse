{{ config(materialized='incremental', grants={'select': ['RETAIL_FABRIC_MIRROR']},
          post_hook="{{ enable_change_tracking() }}", unique_key='product_key', incremental_strategy='delete+insert') }}

{{ scd2_history(
    key='product_key',
    snapshot=ref('stg_product_snapshot'),
    changes=ref('stg_product_changes'),
    tracked=['product_code', 'product_name', 'manufacturer', 'brand', 'color', 'weight_unit', 'weight', 'cost',
             'price', 'category_key', 'category_name', 'sub_category_key', 'sub_category_name']
) }}
