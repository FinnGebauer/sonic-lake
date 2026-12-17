{% macro norm_text(col) -%}
    trim(regexp_replace(lower(coalesce({{ col }}, '')), '[^a-z0-9]+', ' ', 'g'))
{%- endmacro %}

{% macro core_album_norm(col) -%}
    trim(
        regexp_replace(
            regexp_replace(
                regexp_replace(
                    lower(coalesce({{ col }}, '')),
                    '\s*[\(\[][^\)\]]*(deluxe|expanded|remaster|anniversary|reissue|bonus|edition|explicit|clean|version)[^\)\]]*[\)\]]',
                    ' ',
                    'g'
                ),
                '\s*[-–:]\s*(deluxe|expanded|remaster|anniversary|reissue|special|bonus).*$',
                ' ',
                'g'
            ),
            '[^a-z0-9]+',
            ' ',
            'g'
        )
    )
{%- endmacro %}
