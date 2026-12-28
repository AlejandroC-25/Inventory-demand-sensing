-- Compara cada conteo físico con el inventario calculado.
-- Solo guarda los conteos que no cuadraron.

with counts as (

    select
        sku,
        cast(count_date as date) as count_date,
        cast(counted_quantity as integer) as counted_quantity
    from {{ source('bronze', 'inventory_counts') }}

),

compared as (

    -- Lo que debería haber según todos los movimientos hasta ese día.
    select
        c.sku,
        c.count_date,
        c.counted_quantity,
        sum(m.stock_change) as calculated_quantity
    from counts as c
    inner join {{ ref('movements') }} as m
        on c.sku = m.sku and m.event_date <= c.count_date
    group by all

),

gaps as (

    -- La diferencia se arrastra de una semana a otra:
    -- solo interesa lo que cambió desde el conteo anterior.
    select
        *,
        counted_quantity - calculated_quantity as total_gap,
        coalesce(
            lag(counted_quantity - calculated_quantity) over (
                partition by sku order by count_date
            ), 0
        ) as previous_gap
    from compared

)

select
    sku,
    count_date,
    calculated_quantity + previous_gap as expected_quantity,
    counted_quantity,
    total_gap - previous_gap as adjustment
from gaps
where total_gap <> previous_gap