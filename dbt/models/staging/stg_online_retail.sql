-- Corrige tipos y formato. No elimina ni clasifica filas.

with bronze as (

    select * from {{ source('bronze', 'online_retail') }}

),

latest_file as (

    -- Si se cargó más de una versión del Excel, solo se usa la más reciente.
    select * from bronze
    where ingested_at = (select max(ingested_at) from bronze)

)

select
    source_sheet,
    source_row,
    upper(trim(invoice)) as invoice,
    upper(trim(stock_code)) as sku,
    nullif(trim(description), '') as description,
    cast(quantity as integer) as quantity,
    cast(invoice_date as timestamp) as event_ts,
    cast(price as decimal(12, 4)) as unit_price,
    customer_id,
    trim(country) as country,
    run_id,
    ingested_at
from latest_file