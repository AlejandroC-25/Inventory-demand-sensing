"""Califica a Silver contra la clave de respuestas.

Es el único script que puede leer data/simulated/truth.
"""

from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "warehouse.duckdb"
ANSWERS = ROOT / "data" / "simulated" / "truth" / "injected_errors.csv"

with duckdb.connect(str(DB), read_only=True) as con:
    con.execute(
        "create temp table answers as select * from read_csv(?, types={'sku': 'VARCHAR'})",
        [str(ANSWERS)],
    )
    con.sql("""
        with detected as (
            select event_id, quantity, unnest(list_filter([
                case when is_late then 'late' end,
                case when was_duplicated then 'duplicate' end,
                case when was_corrected then 'correction' end,
                case when unit_fix <> 'none' then unit_fix end
            ], lambda x: x is not null)) as error_type
            from main_silver.movements
        )
        select
            coalesce(a.error_type, d.error_type) as error,
            count(a.event_id) as inyectados,
            count(*) filter (where a.event_id = d.event_id) as detectados,
            count(*) filter (where a.event_id is null) as falsas_alarmas,
            count(*) filter (where a.true_quantity = d.quantity) as cantidad_correcta
        from (select * from answers where error_type <> 'missing_file') as a
        full join detected as d
            on a.event_id = d.event_id and a.error_type = d.error_type
        group by 1
        order by 1
    """).show()

    days = con.sql("select missing_date from main_silver.missing_files").fetchall()
    lost = con.sql(
        "select count(*) from answers where error_type = 'missing_file'"
    ).fetchall()[0][0]
    print("Días sin archivo detectados:", ", ".join(str(day) for day, in days))
    print(f"Movimientos perdidos en esos días: {lost}")