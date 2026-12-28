-- Falla si una entrada no coincide con lo que decía la orden de compra.

with expected as (

    select sku, received_date, sum(quantity) as quantity
    from {{ ref('purchase_orders') }}
    where received_date is not null
    group by sku, received_date

)

select m.*, e.quantity as expected_quantity
from {{ ref('movements') }} as m
left join expected as e
    on m.sku = e.sku and m.event_date = e.received_date
where m.movement_type = 'receipt'
    and m.quantity is distinct from e.quantity