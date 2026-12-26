-- Falla si una venta queda negativa o si se canceló antes de existir.

select * from {{ ref('sales') }}
where net_quantity < 0 or cancelled_at < sold_at