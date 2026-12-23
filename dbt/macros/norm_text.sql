{#
  Text as compared by grounding and matching: lower case, whitespace runs collapsed, trimmed. Contoso brand names
  carry trailing spaces ("Contoso  E0800"), which an LLM copying the text normalizes.
#}
{% macro norm_text(x) %}lower(trim(regexp_replace({{ x }}, '\\s+', ' '))){% endmacro %}
