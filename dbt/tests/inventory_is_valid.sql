-- Falla si hay inventario negativo en un día confiable o filas repetidas.

select sku, date
from {{ ref('inventory_daily') }}
group by sku, date
having count(*) > 1 or min(on_hand) filter (where not is_estimated) < 0