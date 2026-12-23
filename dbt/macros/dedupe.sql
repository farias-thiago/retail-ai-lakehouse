{# Keep the first delivery of each id: change feeds and replays can deliver the same record more than once. #}
{% macro first_delivery(id_column) -%}
    qualify row_number() over (partition by {{ id_column }} order by _loaded_at, _source_file, _source_row) = 1
{%- endmacro %}
