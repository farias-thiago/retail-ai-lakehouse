{{ config(alias='dim_customer') }}
{# Every column; the ones with meta.pii in core/_core.yml are masked unless the session has RETAIL_PII_READER. #}
select {{ secure_columns('dim_customer') }}
from {{ ref('dim_customer') }}
