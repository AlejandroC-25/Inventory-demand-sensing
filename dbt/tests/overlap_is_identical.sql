-- Falla si alguna factura repetida no es idéntica en las dos hojas.
-- Si eso pasara, quitar una copia perdería información.

with lines as (

    select
        source_sheet, invoice, sku, description, quantity,
        event_ts, unit_price, customer_id, country
    from {{ ref('stg_online_retail') }}

),

sheet_1 as (
    select * exclude (source_sheet) from lines
    where source_sheet = 'Year 2009-2010'
      and invoice in (select invoice from lines where source_sheet = 'Year 2010-2011')
),

sheet_2 as (
    select * exclude (source_sheet) from lines
    where source_sheet = 'Year 2010-2011'
      and invoice in (select invoice from lines where source_sheet = 'Year 2009-2010')
)

(select * from sheet_1 except all select * from sheet_2)
union all
(select * from sheet_2 except all select * from sheet_1)