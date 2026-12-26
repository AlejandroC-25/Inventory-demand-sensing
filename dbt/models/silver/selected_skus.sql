-- Los 100 productos del proyecto: 50 de rotación alta y 50 media.

with activity as (

    select
        sku,
        count(distinct cast(sold_at as date)) as active_days,
        min(cast(sold_at as date)) as first_sale,
        max(cast(sold_at as date)) as last_sale
    from {{ ref('sales') }}
    group by sku

),

open_days as (

    select count(distinct cast(sold_at as date)) as total_days
    from {{ ref('sales') }}

),

eligible as (

    -- Solo productos con historia completa y venta en más de la mitad de los días.
    select
        sku,
        active_days,
        active_days / total_days as active_share,
        case when active_days / total_days > 0.75 then 'high' else 'medium' end
            as rotation
    from activity
    cross join open_days
    where first_sale <= date '2010-01-31'
        and last_sale >= date '2011-11-01'
        and active_days / total_days > 0.5

)

-- md5 da un orden que parece aleatorio, pero siempre es el mismo.
select sku, rotation, active_days, round(active_share, 3) as active_share
from eligible
qualify row_number() over (partition by rotation order by md5(sku)) <= 50