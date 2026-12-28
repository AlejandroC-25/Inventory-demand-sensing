-- Días en que la tienda vendió, pero no llegó archivo del almacén.

with files as (

    select distinct cast(available_at as date) as file_date
    from {{ source('bronze', 'wms_movements') }}

),

open_days as (

    select distinct cast(sold_at as date) as open_date
    from {{ ref('sales') }}

)

select open_date as missing_date
from open_days
where open_date not in (select file_date from files)
order by missing_date