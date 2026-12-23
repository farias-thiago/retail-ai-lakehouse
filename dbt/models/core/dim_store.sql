{{ config(materialized='incremental', grants={'select': ['RETAIL_FABRIC_MIRROR']},
          post_hook="{{ enable_change_tracking() }}", unique_key='store_key', incremental_strategy='delete+insert') }}

{{ scd2_history(
    key='store_key',
    snapshot=ref('stg_store_snapshot'),
    changes=ref('stg_store_changes'),
    tracked=['store_code', 'geo_area_key', 'country_code', 'country_name', 'state', 'open_date', 'close_date',
             'description', 'square_meters', 'status']
) }}
