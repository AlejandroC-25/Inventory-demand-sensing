-- Una fila por venta, con lo que se canceló después.
-- Cuidado: net_quantity usa información posterior a la venta.
-- Para pronosticar, revisa cancelled_at contra la fecha de corte.

select
    s.line_id,
    s.invoice,
    s.sku,
    s.customer_id,
    s.country,
    s.event_ts as sold_at,
    s.unit_price,
    s.quantity,
    coalesce(m.cancelled_quantity, 0) as cancelled_quantity,
    s.quantity - coalesce(m.cancelled_quantity, 0) as net_quantity,
    m.cancelled_at,
    coalesce(cast(m.cancelled_at as date) = cast(s.event_ts as date), false)
        as cancelled_same_day,
    s.is_exact_repeat
from {{ ref('retail_lines') }} as s
left join {{ ref('cancellation_matches') }} as m on s.line_id = m.sale_id
where s.line_type = 'sale'