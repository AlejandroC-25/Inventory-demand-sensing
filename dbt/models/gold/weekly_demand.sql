-- Piezas pedidas por producto y semana (de lunes a domingo).
-- Incluye lo que no se pudo entregar: es demanda, no venta.

with weeks as (

    -- Solo semanas completas.
    select
        date_trunc('week', sold_at)::date as week_start,
        count(distinct cast(sold_at as date)) as open_days
    from {{ ref('sales') }}
    group by 1
    having week_start >= (select min(sold_at) from {{ ref('sales') }})
        and week_start + 6 <= (select max(sold_at) from {{ ref('sales') }})

),

orders as (

    -- Lo cancelado el mismo día no cuenta como demanda.
    select
        sku,
        date_trunc('week', sold_at)::date as week_start,
        sum(case when cancelled_same_day then net_quantity else quantity end)
            as demand
    from {{ ref('sales') }}
    group by all

)

select
    s.sku,
    w.week_start,
    w.open_days,
    coalesce(o.demand, 0)::integer as demand
from {{ ref('selected_skus') }} as s
cross join weeks as w
left join orders as o on s.sku = o.sku and w.week_start = o.week_start