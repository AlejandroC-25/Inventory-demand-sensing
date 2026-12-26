"""Muestra un resumen de Silver."""

from pathlib import Path

import duckdb

DB = Path(__file__).resolve().parents[1] / "data" / "warehouse.duckdb"

with duckdb.connect(str(DB), read_only=True) as con:
    con.sql("""
        select
            coalesce(line_type, 'TOTAL') as tipo,
            count(*) as lineas,
            sum(quantity) as piezas,
            count(*) filter (where is_exact_repeat) as repetidas
        from main_silver.retail_lines
        group by rollup (line_type)
        order by lineas desc
    """).show()