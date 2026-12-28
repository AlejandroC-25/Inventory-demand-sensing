-- Inventario al cierre de cada día, por producto, ya corregido con los conteos.

with calendar as (

    select unnest(generate_series(
        min(event_date), max(event_date), interval 1 day
    ))::date as date
    from {{ ref('movements') }}

),

grid as (

    -- Una fila por producto y día, aunque no haya habido movimientos.
    select s.sku, c.date
    from {{ ref('selected_skus') }} as s
    cross join calendar as c

),

movements_by_day as (

    select
        sku,
        event_date as date,
        sum(stock_change) as stock_change,
        sum(quantity) filter (where movement_type = 'sale') as sales
    from {{ ref('movements') }}
    group by all

),

orders_by_day as (

    select sku, date, sum(change) as transit_change
    from (
        select sku, order_date as date, quantity as change
        from {{ ref('purchase_orders') }}
        union all
        select sku, received_date, -quantity
        from {{ ref('purchase_orders') }}
        where received_date is not null
    )
    group by all

),

estimated_days as (

    -- Desde que falta un archivo hasta el siguiente conteo, el dato es dudoso.
    select g.sku, g.date
    from grid as g
    inner join {{ ref('missing_files') }} as f on g.date >= f.missing_date
    where not exists (
        select 1 from {{ source('bronze', 'inventory_counts') }} as c
        where c.sku = g.sku
            and cast(c.count_date as date) between f.missing_date and g.date
    )

)

select
    g.sku,
    g.date,
    coalesce(m.sales, 0)::integer as sales,
    coalesce(a.adjustment, 0)::integer as count_adjustment,
    sum(coalesce(m.stock_change, 0) + coalesce(a.adjustment, 0)) over (
        partition by g.sku order by g.date
    )::integer as on_hand,
    sum(coalesce(o.transit_change, 0)) over (
        partition by g.sku order by g.date
    )::integer as in_transit,
    e.sku is not null as is_estimated
from grid as g
left join movements_by_day as m using (sku, date)
left join orders_by_day as o using (sku, date)
left join {{ ref('count_adjustments') }} as a
    on g.sku = a.sku and g.date = a.count_date
left join estimated_days as e on g.sku = e.sku and g.date = e.date