{#
  Governance driven by column meta. A column declared with `config: {meta: {pii: <kind>}}` in the model YAML is:
    - tagged RETAIL.GOVERNANCE.PII = <kind> on the table (post-hook apply_pii_tags, rerun on every build, because
      a full rebuild creates a new table without tags);
    - masked in its SECURE view unless the session has RETAIL_PII_READER (secure_columns);
    - left out of the publish tables that Fabric mirrors (public_columns).
  One declaration drives all three, so a new personal column cannot be tagged but left unmasked.
#}

{% macro pii_columns(model_name) %}
    {%- if not execute -%}{{ return({}) }}{%- endif -%}
    {%- set node = graph.nodes.values() | selectattr('name', 'equalto', model_name) | first -%}
    {%- set out = {} -%}
    {%- for name, col in node.columns.items() -%}
        {%- set meta = (col.config.meta if col.config is defined and col.config.meta else col.meta) or {} -%}
        {%- if meta.get('pii') %}{% do out.update({name | upper: meta['pii']}) %}{% endif -%}
    {%- endfor -%}
    {{ return(out) }}
{% endmacro %}

{% macro apply_pii_tags() %}
    {%- if execute -%}
        {%- set pii = pii_columns(model.name) -%}
        {%- if pii -%}
        alter table {{ this }} modify
        {%- for name, kind in pii.items() %}
            column {{ name }} set tag RETAIL.GOVERNANCE.PII = '{{ kind }}'{{ ',' if not loop.last }}
        {%- endfor -%}
        {%- endif -%}
    {%- endif -%}
{% endmacro %}

{% macro can_see_pii() %}(is_role_in_session('RETAIL_PII_READER') or is_role_in_session('RETAIL_TRANSFORMER')){% endmacro %}

{# The masked form keeps what analysis needs: initials, birth year, email domain, coordinates to about 10 km. #}
{% macro masked(column, kind) -%}
    {%- if kind == 'name' -%} left({{ column }}, 1) || '***'
    {%- elif kind == 'email' -%} left({{ column }}, 1) || '***@' || split_part({{ column }}, '@', 2)
    {%- elif kind == 'birth_date' -%} date_from_parts(year({{ column }}), 1, 1)
    {%- elif kind == 'geo' -%} round({{ column }}, 1)
    {%- else -%} iff({{ column }} is null, null, '***')
    {%- endif -%}
{%- endmacro %}

{% macro secure_columns(model_name) %}
    {%- set pii = pii_columns(model_name) -%}
    {%- set cols = adapter.get_columns_in_relation(ref(model_name)) if execute else [] -%}
    {%- for c in cols %}
    {% if c.name | upper in pii -%}
    iff({{ can_see_pii() }}, {{ c.name }}, {{ masked(c.name, pii[c.name | upper]) }}) as {{ c.name }}
    {%- else -%}
    {{ c.name }}
    {%- endif %}{{ ',' if not loop.last }}
    {%- endfor %}
{% endmacro %}

{% macro public_columns(model_name) %}
    {%- set pii = pii_columns(model_name) -%}
    {%- set cols = adapter.get_columns_in_relation(ref(model_name)) if execute else [] -%}
    {%- for c in cols if c.name | upper not in pii %}
    {{ c.name }}{{ ',' if not loop.last }}
    {%- endfor %}
{% endmacro %}

{# Row security: the session must hold a role mapped to the store's country (pipeline role sees everything). #}
{% macro store_visible(store_key) %}
    (is_role_in_session('RETAIL_TRANSFORMER') or exists (
        select 1
        from {{ source('governance', 'region_access') }} a
        join {{ ref('dim_store') }} s on s.country_code = a.country_code and s.is_current
        where s.store_key = {{ store_key }} and is_role_in_session(a.role_name)
    ))
{% endmacro %}

{# Publish tables are mirrored to Fabric through table streams, which need change tracking on the table. #}
{% macro enable_change_tracking() %}alter table {{ this }} set change_tracking = true{% endmacro %}
