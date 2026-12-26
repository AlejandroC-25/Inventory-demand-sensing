-- Una fila por línea de factura, sin el traslape entre hojas y con su tipo.

with lines as (

    select * from {{ ref('stg_online_retail') }}

),

without_overlap as (

    -- Las facturas del 1 al 9 de diciembre de 2010 vienen en las dos hojas.
    -- Se conserva la copia de la segunda.
    select * from lines
    where not (
        source_sheet = 'Year 2009-2010'
        and invoice in (
            select invoice from lines where source_sheet = 'Year 2010-2011'
        )
    )

),

numbered as (

    select
        *,
        row_number() over (
            partition by invoice order by source_row
        ) as line_number,
        row_number() over (
            partition by
                invoice, sku, description, quantity,
                event_ts, unit_price, customer_id, country
            order by source_row
        ) > 1 as is_exact_repeat
    from without_overlap

)

select
    invoice || '-' || line_number as line_id,
    invoice,
    line_number,
    sku,
    description,
    quantity,
    unit_price,
    customer_id,
    country,
    event_ts,
    -- El orden importa: cada línea toma el primer tipo que cumple.
    case
        when not regexp_full_match(sku, '[0-9]{5}[A-Z]{0,3}') then 'non_product'
        when invoice like 'C%' then 'cancellation'
        when quantity <= 0 then 'stock_adjustment'
        when unit_price = 0 then 'zero_price'
        else 'sale'
    end as line_type,
    is_exact_repeat,
    source_sheet,
    source_row,
    run_id,
    ingested_at
from numbered