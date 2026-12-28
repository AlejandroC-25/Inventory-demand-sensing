-- Una fila por orden de compra, con su versión más reciente.

select
    po_id,
    supplier_id,
    sku,
    cast(quantity as integer) as quantity,
    cast(order_date as date) as order_date,
    cast(promised_eta as date) as promised_eta,
    cast(received_date as date) as received_date,
    cast(available_at as date) as available_at
from {{ source('bronze', 'purchase_orders') }}
qualify row_number() over (
    partition by po_id order by cast(version as integer) desc
) = 1