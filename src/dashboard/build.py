"""Genera docs/index.html: el tablero del proyecto en una sola página."""

import json
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
TEMPLATE = Path(__file__).with_name("template.html")
OUTPUT = ROOT / "docs" / "index.html"

TRUTH = (DATA / "simulated" / "truth" / "truth_daily.parquet").as_posix()
FORECASTS = (DATA / "gold" / "forecasts.parquet").as_posix()
POLICIES = (DATA / "gold" / "policy_results.parquet").as_posix()
SUPPLIERS = (DATA / "bronze" / "suppliers" / "suppliers.parquet").as_posix()
PRODUCTS = (DATA / "bronze" / "products" / "products.parquet").as_posix()

# Porcentaje de productos con inventario exacto, por semana.
ACCURACY = f"""
    with compared as (
        select
            i.date,
            t.closing_stock,
            i.on_hand,
            i.on_hand - sum(i.count_adjustment) over (
                partition by i.sku order by i.date
            ) as without_counts
        from main_silver.inventory_daily as i
        inner join read_parquet('{TRUTH}') as t on i.sku = t.sku and i.date = t.date
    )
    select
        date::varchar as date,
        avg((without_counts = closing_stock)::integer) as without_counts,
        avg((on_hand = closing_stock)::integer) as with_counts
    from compared
    group by date
    order by date
"""

# Días reales de entrega, por mes en que se hizo el pedido.
DELIVERIES = f"""
    select
        v.supplier_name as supplier,
        date_trunc('month', o.order_date)::date::varchar as month,
        avg(o.received_date - o.order_date) as days,
        any_value(v.promised_lead_time::integer) as promised
    from main_silver.purchase_orders as o
    inner join read_parquet('{SUPPLIERS}') as v on o.supplier_id = v.supplier_id
    -- Diciembre de 2011 queda fuera: solo se ven las entregas que llegaron rápido.
    where o.received_date is not null and o.order_date < date '2011-12-01'
    group by all
    order by supplier, month
"""

# Demanda atendida, sin contar los días en que falta el archivo.
SERVED = f"""
    with demand as (
        select
            sku,
            cast(sold_at as date) as date,
            sum(case when cancelled_same_day then net_quantity else quantity end) as qty
        from main_silver.sales
        group by all
    )
    select
        date_trunc('quarter', i.date)::date::varchar as quarter,
        p.supplier_id = 'S3' as is_late_supplier,
        sum(i.sales) / sum(d.qty) as served
    from main_silver.inventory_daily as i
    inner join demand as d on i.sku = d.sku and i.date = d.date
    inner join read_parquet('{PRODUCTS}') as p on i.sku = p.sku
    where i.date not in (select missing_date from main_silver.missing_files)
        and i.date >= date '2010-01-01'
    group by all
    order by quarter
"""

FORECAST_ERROR = f"""
    select
        sum(abs(leaky_reported - target_demand)) / sum(target_demand) as leaky_reported,
        sum(abs(leaky_real - target_demand)) / sum(target_demand) as leaky_real,
        sum(abs(honest - target_demand)) / sum(target_demand) as honest,
        sum(abs(median_8w - target_demand)) / sum(target_demand) as median
    from read_parquet('{FORECASTS}')
    where target_week >= (
        select max(target_week) - 25 * 7 from read_parquet('{FORECASTS}')
    )
"""

POLICY_RESULTS = f"""
    select
        case policy
            when 'Política inicial' then 'Initial policy'
            when 'Con fuga' then 'Leaky model'
            when 'Honesto' then 'Honest model'
            when 'Honesto, prometido' then 'Honest, promised times'
            else '8-week median'
        end as policy,
        avg(served) as served,
        avg(served_s3) as served_late_supplier,
        avg(average_stock) as stock,
        avg(lost_value) as lost_value
    from read_parquet('{POLICIES}')
    where level in ('-', '95%')
    group by policy
    order by served
"""

STOCK = f"""
    select
        i.sku,
        max_by(s.description, s.event_ts) as product,
        any_value(v.supplier_name) as supplier,
        any_value(i.stock) as stock
    from (
        select sku, list(on_hand order by date) as stock
        from main_silver.inventory_daily
        group by sku
    ) as i
    inner join main_silver.retail_lines as s on i.sku = s.sku and s.line_type = 'sale'
    inner join read_parquet('{PRODUCTS}') as p on i.sku = p.sku
    inner join read_parquet('{SUPPLIERS}') as v on p.supplier_id = v.supplier_id
    group by i.sku
    order by product
"""


def rows(con, query: str) -> list[dict]:
    result = con.execute(query)
    names = [column[0] for column in result.description]
    return [dict(zip(names, row)) for row in result.fetchall()]


def main() -> None:
    with duckdb.connect(str(DATA / "warehouse.duckdb"), read_only=True) as con:
        data = {
            "accuracy": rows(con, ACCURACY),
            "deliveries": rows(con, DELIVERIES),
            "served": rows(con, SERVED),
            "forecast": rows(con, FORECAST_ERROR)[0],
            "policies": rows(con, POLICY_RESULTS),
            "stock": rows(con, STOCK),
            "unreliable": [row["date"] for row in rows(con, """
                select distinct date::varchar as date
                from main_silver.inventory_daily where is_estimated order by date
            """)],
        }

    # "</" se escapa para que ningún texto pueda cerrar la etiqueta <script>.
    payload = json.dumps(data, separators=(",", ":"), default=float).replace("</", "<\\/")
    page = TEMPLATE.read_text(encoding="utf-8").replace("/*DATA*/null", payload)
    OUTPUT.parent.mkdir(exist_ok=True)
    OUTPUT.write_text(page, encoding="utf-8", newline="\n")
    print(f"Tablero listo: {OUTPUT} ({OUTPUT.stat().st_size / 1024:,.0f} KB)")


if __name__ == "__main__":
    main()