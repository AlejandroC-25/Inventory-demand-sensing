"""Simula el inventario diario de 100 productos a partir de ventas reales.

La demanda es real; inventario, compras y proveedores son simulados.
Esta es la "verdad" del proyecto: todavía no tiene errores.
"""

import hashlib
import math
import random
from collections import defaultdict, deque
from datetime import date, timedelta
from pathlib import Path

import duckdb
import polars as pl

ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / "data" / "warehouse.duckdb"
OUTPUT = ROOT / "data" / "simulated" / "truth"

SEED = 42
START_DAYS = 90     # días para estimar el inventario inicial
WINDOW_DAYS = 28    # días para calcular la venta promedio
SAFETY_DAYS = 7     # colchón de la política inicial
COVER_DAYS = 14     # días extra que cubre cada compra
LOSS_RATE = 0.01    # probabilidad diaria de perder algunas piezas

# Días prometidos por cada proveedor.
SUPPLIERS = {"S1": 5, "S2": 7, "S3": 10, "S4": 14, "S5": 21}

# Este proveedor empieza a tardar más a mitad del periodo.
LATE_SUPPLIER = "S3"
LATE_FROM = date(2011, 1, 1)
LATE_FACTOR = 1.6


def load_inputs():
    with duckdb.connect(str(DB), read_only=True) as con:
        skus = con.sql("""
            select sku, rotation from main_silver.selected_skus
            order by rotation, md5(sku)
        """).fetchall()

        # Lo cancelado el mismo día no cuenta como demanda.
        demand = con.sql("""
            select sku, cast(sold_at as date),
                sum(case when cancelled_same_day then net_quantity else quantity end)
            from main_silver.sales
            where sku in (select sku from main_silver.selected_skus)
            group by all
        """).fetchall()

        # Lo cancelado después regresa al almacén ese día.
        returns = con.sql("""
            select sku, cast(sold_at as date), cast(cancelled_at as date),
                sum(cancelled_quantity)
            from main_silver.sales
            where sku in (select sku from main_silver.selected_skus)
                and cancelled_at is not null and not cancelled_same_day
            group by all
            order by all
        """).fetchall()

        open_days = {row[0] for row in con.sql(
            "select distinct cast(sold_at as date) from main_silver.sales"
        ).fetchall()}

    demand = {(sku, day): int(qty) for sku, day, qty in demand}
    returns_by_day = defaultdict(list)
    for sku, sold_on, returned_on, qty in returns:
        returns_by_day[sku, returned_on].append((sold_on, int(qty)))
    return skus, demand, returns_by_day, open_days


def actual_lead_time(rng: random.Random, supplier: str, ordered_on: date) -> int:
    mean = SUPPLIERS[supplier]
    if supplier == LATE_SUPPLIER and ordered_on >= LATE_FROM:
        mean *= LATE_FACTOR
    # Promedio igual a "mean", con variación de 25 %.
    return max(1, round(rng.gammavariate(16, mean / 16)))


def simulate():
    skus, demand, returns_by_day, open_days = load_inputs()
    first, last = min(open_days), max(open_days)
    calendar = [first + timedelta(days=i) for i in range((last - first).days + 1)]

    daily, orders, products = [], [], []

    for i, (sku, rotation) in enumerate(skus):
        # Cada producto tiene su propio azar: cambiar uno no altera a los demás.
        rng = random.Random(f"{SEED}-{sku}")
        supplier = list(SUPPLIERS)[i % len(SUPPLIERS)]
        promised = SUPPLIERS[supplier]
        case_size = rng.choice([6, 12, 24])
        products.append((sku, rotation, supplier, case_size))

        # Punto de partida: inventario según la venta de los primeros meses.
        start_rate = sum(
            demand.get((sku, day), 0) for day in calendar[:START_DAYS]
        ) / START_DAYS
        recent_sales = deque([start_rate] * WINDOW_DAYS, maxlen=WINDOW_DAYS)
        on_hand = math.ceil(start_rate * (promised + SAFETY_DAYS + COVER_DAYS))
        in_transit = 0
        arrivals = defaultdict(int)
        fill_rate = {}

        for day in calendar:
            is_open = day in open_days
            opening = on_hand

            # 1. Recibir. Si está cerrado, llega el siguiente día abierto.
            receipt = 0
            if is_open:
                for eta in [d for d in arrivals if d <= day]:
                    receipt += arrivals.pop(eta)
            on_hand += receipt
            in_transit -= receipt

            # 2. Regresar lo cancelado, en proporción a lo que sí se entregó.
            returned = sum(
                math.floor(qty * fill_rate.get(sold_on, 0))
                for sold_on, qty in returns_by_day.get((sku, day), [])
            )
            on_hand += returned

            # 3. Vender hasta donde alcance.
            wanted = demand.get((sku, day), 0)
            sold = min(wanted, on_hand)
            on_hand -= sold
            fill_rate[day] = sold / wanted if wanted else 0

            # 4. Perder algunas piezas de vez en cuando.
            loss = 0
            if is_open and rng.random() < LOSS_RATE:
                loss = min(on_hand, rng.randint(1, 5))
            on_hand -= loss

            # 5. Comprar si el inventario ya no cubre la espera.
            # En desabasto se vende de menos, así que ese día no baja el promedio.
            rate = sum(recent_sales) / WINDOW_DAYS
            recent_sales.append(max(sold, rate) if sold < wanted else sold)
            rate = sum(recent_sales) / WINDOW_DAYS

            # Siempre se busca tener al menos una caja.
            ordered = 0
            reorder_point = max(rate * (promised + SAFETY_DAYS), case_size)
            position = on_hand + in_transit
            if is_open and position < reorder_point:
                target = reorder_point + rate * COVER_DAYS
                ordered = math.ceil((target - position) / case_size) * case_size
                eta = day + timedelta(days=actual_lead_time(rng, supplier, day))
                arrivals[eta] += ordered
                in_transit += ordered
                orders.append((
                    f"PO-{sku}-{day:%Y%m%d}", sku, supplier, ordered, day,
                    day + timedelta(days=promised), eta,
                ))

            daily.append((
                day, sku, is_open, opening, receipt, returned, wanted, sold,
                wanted - sold, loss, ordered, on_hand, in_transit,
            ))

    truth = pl.DataFrame(daily, orient="row", schema=[
        "date", "sku", "is_open", "opening_stock", "receipts", "returns",
        "demand", "sales", "lost_sales", "losses", "ordered",
        "closing_stock", "in_transit",
    ])
    purchase_orders = pl.DataFrame(orders, orient="row", schema=[
        "po_id", "sku", "supplier_id", "quantity", "order_date",
        "promised_eta", "actual_eta",
    ])
    product_table = pl.DataFrame(products, orient="row", schema=[
        "sku", "rotation", "supplier_id", "units_per_case",
    ])
    return truth, purchase_orders, product_table


def validate(truth: pl.DataFrame) -> None:
    """Detiene todo si el inventario no cuadra."""
    expected = (
        pl.col("opening_stock") + pl.col("receipts") + pl.col("returns")
        - pl.col("sales") - pl.col("losses")
    )
    if truth.filter(pl.col("closing_stock") != expected).height:
        raise ValueError("Hay días en que el inventario no cuadra")
    if truth.filter(pl.min_horizontal("closing_stock", "in_transit") < 0).height:
        raise ValueError("Hay inventario negativo")

    previous = pl.col("closing_stock").shift(1).over("sku", order_by="date")
    if truth.filter(pl.col("opening_stock") != previous).height:
        raise ValueError("El inventario inicial no coincide con el cierre anterior")


def main() -> None:
    truth, purchase_orders, products = simulate()
    validate(truth)

    OUTPUT.mkdir(parents=True, exist_ok=True)
    truth.write_parquet(OUTPUT / "truth_daily.parquet")
    purchase_orders.write_parquet(OUTPUT / "purchase_orders.parquet")
    products.write_parquet(OUTPUT / "products.parquet")

    demand, sales = truth["demand"].sum(), truth["sales"].sum()
    stockouts = truth.filter(pl.col("lost_sales") > 0).height
    selling = truth.filter(pl.col("demand") > 0).height
    late = purchase_orders.group_by(
        "supplier_id", (pl.col("order_date") >= LATE_FROM).alias("since_2011")
    ).agg(
        (pl.col("actual_eta") - pl.col("order_date")).dt.total_days().mean().round(1)
        .alias("avg_days")
    ).pivot("since_2011", index="supplier_id", values="avg_days").sort("supplier_id")

    print("El inventario cuadra todos los días")
    print(f"Productos:          {products.height}")
    print(f"Filas diarias:      {truth.height:,}")
    print(f"Órdenes de compra:  {purchase_orders.height:,}")
    print(f"Demanda atendida:   {sales / demand:.1%}")
    print(f"Días con desabasto: {stockouts / selling:.1%} de los días con demanda")
    print("Días reales de entrega (antes de 2011 / desde 2011):")
    for row in late.iter_rows(named=True):
        print(f"  {row['supplier_id']}: {row['false']} / {row['true']}")
    print(f"Huella: {hashlib.sha256(truth.write_csv().encode()).hexdigest()[:12]}")


if __name__ == "__main__":
    main()