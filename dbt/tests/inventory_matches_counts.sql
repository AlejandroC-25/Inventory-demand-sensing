-- Falla si el inventario no coincide con lo que se contó en el almacén.

select i.sku, i.date, i.on_hand, c.counted_quantity
from {{ ref('inventory_daily') }} as i
inner join {{ source('bronze', 'inventory_counts') }} as c
    on i.sku = c.sku and i.date = cast(c.count_date as date)
where i.on_hand <> cast(c.counted_quantity as integer)