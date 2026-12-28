-- Una fila por movimiento de almacén, en piezas y con sus problemas marcados.

with typed as (

    select
        event_id,
        cast(version as integer) as version,
        sku,
        movement_type,
        cast(quantity as integer) as quantity,
        uom,
        cast(event_date as date) as event_date,
        cast(available_at as date) as available_at
    from {{ source('bronze', 'wms_movements') }}

),

latest as (

    -- Se queda la última versión, pero se recuerda qué pasó con el movimiento.
    select
        *,
        min(available_at) over (partition by event_id) as first_seen_at,
        max(version) over (partition by event_id) > 1 as was_corrected,
        count(*) over (partition by event_id, version) > 1 as was_duplicated
    from typed
    qualify row_number() over (partition by event_id order by version desc) = 1

),

expected_receipts as (

    -- Lo que debía llegar según las órdenes de compra.
    select sku, received_date, sum(quantity) as expected_quantity
    from {{ ref('purchase_orders') }}
    where received_date is not null
    group by sku, received_date

),

with_units as (

    select
        m.*,
        p.units_per_case::integer as units_per_case,
        case
            when m.uom = 'CASE' then 'declared_case'
            -- Dice piezas, pero solo cuadra con la orden si son cajas.
            when m.movement_type = 'receipt'
                and m.quantity <> e.expected_quantity
                and m.quantity * p.units_per_case::integer = e.expected_quantity
                then 'undeclared_case'
            else 'none'
        end as unit_fix
    from latest as m
    inner join {{ source('bronze', 'products') }} as p on m.sku = p.sku
    left join expected_receipts as e
        on m.movement_type = 'receipt'
        and m.sku = e.sku
        and m.event_date = e.received_date

)

select
    event_id,
    sku,
    movement_type,
    event_date,
    first_seen_at,
    available_at,
    case when unit_fix = 'none' then quantity else quantity * units_per_case end
        as quantity,
    -- Con signo: lo que entra suma y lo que sale resta.
    case when movement_type in ('sale', 'loss') then -1 else 1 end
        * case when unit_fix = 'none' then quantity else quantity * units_per_case end
        as stock_change,
    first_seen_at > event_date as is_late,
    was_corrected,
    was_duplicated,
    unit_fix
from with_units