{{ config(materialized='incremental', unique_key='customer_key', incremental_strategy='delete+insert',
          cluster_by=['customer_key'], post_hook="{{ apply_pii_tags() }}") }}

{{ scd2_history(
    key='customer_key',
    snapshot=ref('int_customer_snapshot'),
    snapshot_valid_from='valid_from',
    changes=ref('stg_customer_changes'),
    tracked=['geo_area_key', 'customer_since', 'customer_until', 'continent', 'gender', 'title', 'given_name',
             'middle_initial', 'surname', 'street_address', 'city', 'state', 'state_full', 'zip_code', 'country',
             'country_full', 'birthday', 'occupation', 'company', 'vehicle', 'latitude', 'longitude'],
    pii=['given_name', 'middle_initial', 'surname', 'street_address', 'birthday', 'latitude', 'longitude',
         'occupation', 'company', 'vehicle', 'loyalty_email'],
    feeds=[{'model': ref('int_customer_loyalty_events'), 'source': 'loyalty',
            'columns': ['is_loyalty_member', 'loyalty_since', 'loyalty_email']}]
) }}
