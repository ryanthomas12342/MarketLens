{#
  By default dbt names a custom schema "<target schema>_<custom schema>", e.g. public_staging.
  This override uses the custom schema exactly as written, so models land in "staging" and
  "marts", matching the layers described in ARCHITECTURE.md.
#}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- if custom_schema_name is none -%}
        {{ target.schema }}
    {%- else -%}
        {{ custom_schema_name | trim }}
    {%- endif -%}
{%- endmacro %}
