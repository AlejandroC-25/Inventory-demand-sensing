"""Compara el inventario de Silver con el inventario verdadero, día por día."""

from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "warehouse.duckdb"
TRUTH = ROOT / "data" / "simulated" / "truth" / "truth_daily.parquet"

with duckdb.connect(str(DB), read_only=True) as con:
    rows = con.execute("""
        with compared as (
            select
                i.*,
                t.closing_stock,
                t.in_transit as true_in_transit,
                -- Cómo se vería el inventario sin usar los conteos.
                i.on_hand - sum(i.count_adjustment) over (
                    partition by i.sku order by i.date
                ) as without_counts
            from main_silver.inventory_daily as i
            inner join read_parquet(?) as t on i.sku = t.sku and i.date = t.date
        )
        select
            count(*),
            avg((without_counts = closing_stock)::integer),
            avg((on_hand = closing_stock)::integer),
            count(*) filter (where on_hand <> closing_stock),
            count(*) filter (where on_hand <> closing_stock and is_estimated),
            count(*) filter (where is_estimated),
            avg((in_transit = true_in_transit)::integer)
        from compared
    """, [str(TRUTH)]).fetchall()[0]
    adjustments = con.sql(
        "select count(*), sum(abs(adjustment)) from main_silver.count_adjustments"
    ).fetchall()[0]
    missing = con.sql("select count(*) from main_silver.missing_files").fetchall()[0][0]

total, before, after, wrong, wrong_flagged, flagged, transit = rows
print(f"Filas comparadas (producto y día):  {total:,}")
print(f"Días sin archivo:                   {missing}")
print(f"Ajustes por conteo:                 {adjustments[0]} ({adjustments[1]:,} piezas)")
print(f"Inventario exacto sin conteos:      {before:.1%}")
print(f"Inventario exacto con conteos:      {after:.2%}")
print(f"Filas incorrectas restantes:        {wrong}")
print(f"  de ellas, marcadas como dudosas:  {wrong_flagged}")
print(f"Filas marcadas como dudosas:        {flagged}")
print(f"Mercancía en camino exacta:         {transit:.1%}")