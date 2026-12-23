{#
  The entity resolution judge. Changing the wording, the model or the schema means a new version: the version is
  part of the cache key, so old answers are never reused for a new prompt, and the eval baseline is per version.
#}
{% macro er_judge_prompt_version() %}er-judge-v2{% endmacro %}

{#
  v1 -> v2: v1 rejected every pair where only the name matched (moved, no birthday given), 8 of 8 true pairs in the
  January band. v2 tells the judge how common record B's full name is, and that a move or a missing birthday is not
  evidence against a match.
#}
{% macro er_judge_prompt(signup_text, candidate_text, name_count) %}
'You match customer records for a retailer. Record A was typed by hand into a loyalty sign-up form. Record B is a '
|| 'record we already hold. Decide if they describe the same real person.\n'
|| 'The same person often appears with a nickname, a typo, a missing middle initial, an abbreviated street type, '
|| 'first and last name swapped, day and month swapped in the birthday, a missing birthday or a new address after '
|| 'moving, so a different address or a missing birthday is not by itself evidence against a match. Different '
|| 'people can share a full name, and family members share a surname and an address. How common the name is '
|| 'matters: a rare name shared by both records is strong evidence, a common one is weak.\n'
|| 'Record A: ' || {{ signup_text }} || '\n'
|| 'Record B: ' || {{ candidate_text }} || '\n'
|| 'Customers in our records with exactly the name of record B in this country: ' || {{ name_count }} || '\n'
|| 'Answer with same_person, a confidence from 0 to 1, and a reason of at most 20 words.'
{% endmacro %}

{% macro er_judge_schema() %}
{'type': 'json', 'schema': {'type': 'object', 'properties': {
    'same_person': {'type': 'boolean'}, 'confidence': {'type': 'number'}, 'reason': {'type': 'string'}},
  'required': ['same_person', 'confidence', 'reason']}}
{% endmacro %}
