{#
  Embedding per distinct record text, computed once (cache keyed by text hash) and never recomputed by a full refresh.
#}
{{ config(materialized='incremental', unique_key='text_hash', full_refresh=false) }}

with todo as (
    select text_hash, any_value(record_text) as record_text
    from {{ ref('ai_identity_records') }}
    {% if is_incremental() %} where text_hash not in (select text_hash from {{ this }}) {% endif %}
    group by text_hash
)

select text_hash,
       ai_embed('{{ var("er_embed_model") }}', record_text) as embedding,
       '{{ var("er_embed_model") }}' as embed_model,
       current_timestamp() as embedded_at
from todo
