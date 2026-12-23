{#
  Review extraction. The version is part of the cache key and of the eval baseline (see er_judge_prompt.sql).
  Every value must be copied from the review text, so the grounding check can verify it with a substring test.
#}
{% macro review_extract_prompt_version() %}review-extract-v2{% endmacro %}

{#
  v1 -> v2 (January errors only): product mentions dropped the brand ("Datum X300" for "A. Datum X300"); neutral
  sentences such as "Just got my package" became a delivery aspect; one model code ("E125") was read as an order
  number.
#}
{% macro review_extract_prompt(review_text) %}
'Extract structured facts from this customer review of a consumer electronics retailer. The review can be in '
|| 'English, Spanish, French or German.\n'
|| '- language: the language code of the review (en, es, fr or de).\n'
|| '- order_number: the order number exactly as written, only when the review presents it as an order number; '
|| 'digits that are part of a product name or model are never an order number. Empty string if there is none.\n'
|| '- product_mention: the product as named in the review, including its brand, copied exactly (same spelling and '
|| 'case, without surrounding words such as "I bought"), or an empty string if no product is named.\n'
|| '- aspects: one entry for each aspect the review actually talks about, among quality, delivery, price, '
|| 'packaging and support, with its sentiment (positive or negative) and evidence: the exact words of the review '
|| 'that show it, copied verbatim. Only include an aspect when the review states a clear positive or negative '
|| 'opinion about it; neutral facts such as having received the package are not an opinion about delivery.\n'
|| 'Review: ' || {{ review_text }}
{% endmacro %}

{% macro review_extract_schema() %}
{'type': 'json', 'schema': {'type': 'object', 'properties': {
    'language': {'type': 'string', 'enum': ['en', 'es', 'fr', 'de']},
    'order_number': {'type': 'string'},
    'product_mention': {'type': 'string'},
    'aspects': {'type': 'array', 'items': {'type': 'object', 'properties': {
        'aspect': {'type': 'string', 'enum': ['quality', 'delivery', 'price', 'packaging', 'support']},
        'sentiment': {'type': 'string', 'enum': ['positive', 'negative']},
        'evidence': {'type': 'string'}},
      'required': ['aspect', 'sentiment', 'evidence']}}},
  'required': ['language', 'order_number', 'product_mention', 'aspects']}}
{% endmacro %}
