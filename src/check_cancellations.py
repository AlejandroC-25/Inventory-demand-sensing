"""Muestra cuántas cancelaciones se pudieron relacionar con su venta."""

from pathlib import Path

import duckdb

DB = Path(__file__).resolve().parents[1] / "data" / "warehouse.duckdb"

with duckdb.connect(str(DB), read_only=True) as con:
    con.sql("""
        select
            coalesce(m.match_type, 'unmatched') as resultado,
            count(*) as cancelaciones,
            round(100.0 * count(*) / sum(count(*)) over (), 1) as porcentaje,
            sum(-r.quantity) as piezas
        from main_silver.retail_lines as r
        left join main_silver.cancellation_matches as m
            on r.line_id = m.cancellation_id
        where r.line_type = 'cancellation'
        group by 1
        order by 2 desc
    """).show()

    con.sql("""
        select invoice, sku, quantity, net_quantity, sold_at, cancelled_at
        from main_silver.sales
        where invoice = '581483'
    """).show()