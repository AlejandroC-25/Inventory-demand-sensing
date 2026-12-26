-- Relaciona cada cancelación con la venta que revierte.
-- Coinciden cliente y producto, y la venta debe ser anterior.
-- Cada venta y cada cancelación se usan una sola vez.

with sales as (

    select line_id, customer_id, sku, quantity, event_ts
    from {{ ref('retail_lines') }}
    where line_type = 'sale' and customer_id is not null

),

cancellations as (

    select line_id, customer_id, sku, -quantity as quantity, event_ts
    from {{ ref('retail_lines') }}
    where line_type = 'cancellation' and customer_id is not null

),

candidates as (

    select
        c.line_id as cancellation_id,
        s.line_id as sale_id,
        c.quantity as cancelled_quantity,
        s.quantity as sold_quantity,
        s.event_ts as sold_at,
        c.event_ts as cancelled_at
    from cancellations as c
    inner join sales as s
        on c.customer_id = s.customer_id
        and c.sku = s.sku
        and s.event_ts <= c.event_ts
        and s.quantity >= c.quantity

),

-- Primero, las que cancelan exactamente la cantidad vendida.
full_matches as (

    select * from candidates
    where sold_quantity = cancelled_quantity
    qualify
        row_number() over (
            partition by cancellation_id order by sold_at desc, sale_id
        ) = 1
        and row_number() over (
            partition by sale_id order by cancelled_at, cancellation_id
        ) = 1

),

-- Después, las que cancelan solo una parte.
partial_matches as (

    select * from candidates
    where sold_quantity > cancelled_quantity
        and cancellation_id not in (select cancellation_id from full_matches)
        and sale_id not in (select sale_id from full_matches)
    qualify
        row_number() over (
            partition by cancellation_id order by sold_at desc, sale_id
        ) = 1
        and row_number() over (
            partition by sale_id order by cancelled_at, cancellation_id
        ) = 1

)

select *, 'full' as match_type from full_matches
union all
select *, 'partial' as match_type from partial_matches