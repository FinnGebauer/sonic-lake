{% macro norm_text(col) -%}
    trim(regexp_replace(lower(strip_accents(coalesce({{ col }}, ''))), '[^\p{L}\p{N}]+', ' ', 'g'))
{%- endmacro %}

{% macro core_album_norm(col) -%}
    trim(
        regexp_replace(
            regexp_replace(
                regexp_replace(
                    lower(strip_accents(coalesce({{ col }}, ''))),
                    '\s*[\(\[][^\)\]]*(deluxe|expanded|remaster|anniversary|reissue|bonus|edition|explicit|clean|version)[^\)\]]*[\)\]]',
                    ' ',
                    'g'
                ),
                '\s*[-–:]\s*(deluxe|expanded|remaster|anniversary|reissue|special|bonus).*$',
                ' ',
                'g'
            ),
            '[^\p{L}\p{N}]+',
            ' ',
            'g'
        )
    )
{%- endmacro %}
