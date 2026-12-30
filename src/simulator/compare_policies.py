"""Mide qué pasa en el almacén cuando cada pronóstico decide las compras.

Todas las opciones parten del mismo inventario y enfrentan la misma demanda.
Se repite con varios escenarios de entregas para no confundir suerte con mejora.
No se simulan devoluciones ni pérdidas de mercancía.
"""

import math
import random
from collections import defaultdict, deque
from datetime import timedelta
from statistics import mean, pstdev

import duckdb
import polars as pl
from simulate import (
    COVER_DAYS, DB, ROOT, SAFETY_DAYS, SUPPLIERS, WINDOW_DAYS, actual_lead_time,
)
from simulate import OUTPUT as TRUTH

FORECASTS = ROOT / "data" / "gold" / "forecasts.parquet"
RESULTS = ROOT / "data" / "gold" / "policy_results.parquet"

SCENARIOS = 20
TEST_WEEKS = 26
LEAD_TIME_HISTORY = 180   # días hacia atrás para medir a cada proveedor
SERVICE_LEVELS = {"90%": 1.28, "95%": 1.65, "98%": 2.05}

# Para cada opción: lo que pronostica y lo que creía pronosticar en la prueba.
POLICIES = {
    "Con fuga": ("leaky_real", "leaky_reported"),
    "Honesto": ("honest", "honest"),
    "Mediana 8 semanas": ("median_8w", "median_8w"),
}


def load_inputs():
    forecasts = pl.read_parquet(FORECASTS)
    truth = pl.read_parquet(TRUTH / "truth_daily.parquet")
    orders = pl.read_parquet(TRUTH / "purchase_orders.parquet")
    products = pl.read_parquet(TRUTH / "products.parquet")

    weeks = forecasts["target_week"].unique().sort().to_list()[-TEST_WEEKS:]
    start = weeks[0]
    days = [start + timedelta(days=i) for i in range(TEST_WEEKS * 7)]

    with duckdb.connect(str(DB), read_only=True) as con:
        prices = dict(con.sql("""
            select sku, median(unit_price)::double from main_silver.sales group by sku
        """).fetchall())

    # Cómo entregó cada proveedor en los últimos meses, no lo que promete.
    received = orders.filter(
        pl.col("actual_eta") < start,
        pl.col("actual_eta") >= start - timedelta(days=LEAD_TIME_HISTORY),
    ).with_columns(
        (pl.col("actual_eta") - pl.col("order_date")).dt.total_days().alias("days")
    )
    lead_times = {}
    for supplier in SUPPLIERS:
        observed = received.filter(pl.col("supplier_id") == supplier)["days"].to_list()
        lead_times[supplier] = (mean(observed), pstdev(observed))

    # Fotografía del almacén el día antes de empezar.
    items = []
    for sku, _, supplier, case_size in products.iter_rows():
        history = truth.filter(
            pl.col("sku") == sku, pl.col("date") < start
        ).sort("date")
        pending = orders.filter(
            pl.col("sku") == sku,
            pl.col("order_date") < start,
            pl.col("actual_eta") >= start,
        )
        arrivals = dict(
            pending.group_by("actual_eta").agg(pl.sum("quantity")).iter_rows()
        )
        # Lo que llegó con la tienda cerrada se recibe el primer día.
        waiting = history["in_transit"][-1] - sum(arrivals.values())
        arrivals[start] = arrivals.get(start, 0) + waiting
        items.append({
            "sku": sku, "supplier": supplier, "case": case_size,
            "stock": history["closing_stock"][-1], "arrivals": arrivals,
            "recent": history["sales"].tail(WINDOW_DAYS).to_list(),
        })

    demand = {
        (sku, day): qty
        for sku, day, qty in truth.select("sku", "date", "demand").iter_rows()
    }
    open_days = set(truth.filter("is_open")["date"])
    return forecasts, items, demand, open_days, days, prices, lead_times


def build_plan(forecasts, columns, days):
    """Por producto y semana: venta diaria esperada y error conocido hasta entonces."""
    used, believed = columns
    plan = {}
    for (sku,), rows in forecasts.sort("target_week").group_by("sku"):
        past_errors = []
        for row in rows.iter_rows(named=True):
            if row["target_week"] >= days[0]:
                recent = past_errors[-TEST_WEEKS:]
                plan[sku, row["target_week"]] = (
                    row[used] / 7, math.sqrt(mean(recent))
                )
            past_errors.append((row[believed] - row["target_demand"]) ** 2)
    return plan


def run(scenario, items, demand, open_days, days, prices, lead_times, plan, z):
    """Simula las 26 semanas. Sin plan, usa la política inicial del proyecto."""
    totals = defaultdict(float)

    for item in items:
        sku, supplier, case = item["sku"], item["supplier"], item["case"]
        stock = item["stock"]
        arrivals = defaultdict(int, item["arrivals"])
        in_transit = sum(arrivals.values())
        recent = deque(item["recent"], maxlen=WINDOW_DAYS)

        for day in days:
            is_open = day in open_days
            if is_open:
                for eta in [d for d in arrivals if d <= day]:
                    quantity = arrivals.pop(eta)
                    stock += quantity
                    in_transit -= quantity

            wanted = demand[sku, day]
            sold = min(wanted, stock)
            stock -= sold

            if plan is None:
                rate = sum(recent) / WINDOW_DAYS
                recent.append(max(sold, rate) if sold < wanted else sold)
                rate = sum(recent) / WINDOW_DAYS
                reorder_point = rate * (SUPPLIERS[supplier] + SAFETY_DAYS)
            else:
                rate, weekly_error = plan[sku, day - timedelta(days=day.weekday())]
                wait, wait_variation = lead_times[supplier]
                # Colchón por errores del pronóstico y por retrasos del proveedor.
                safety_stock = z * math.sqrt(
                    wait / 7 * weekly_error**2 + (rate * wait_variation) ** 2
                )
                reorder_point = rate * wait + safety_stock

            reorder_point = max(reorder_point, case)
            position = stock + in_transit
            if is_open and position < reorder_point:
                target = reorder_point + rate * COVER_DAYS
                quantity = math.ceil((target - position) / case) * case
                # Mismo escenario, producto y día: misma espera para todas las opciones.
                rng = random.Random(f"{scenario}-{sku}-{day}")
                eta = day + timedelta(days=actual_lead_time(rng, supplier, day))
                arrivals[eta] += quantity
                in_transit += quantity

            totals["demand"] += wanted
            totals["sold"] += sold
            totals["stock"] += stock
            totals["lost_value"] += (wanted - sold) * prices[sku]
            if supplier == "S3":
                totals["demand_s3"] += wanted
                totals["sold_s3"] += sold

    return {
        "served": totals["sold"] / totals["demand"],
        "served_s3": totals["sold_s3"] / totals["demand_s3"],
        "average_stock": totals["stock"] / len(days),
        "lost_value": totals["lost_value"],
    }


def main() -> None:
    forecasts, items, demand, open_days, days, prices, lead_times = load_inputs()
    shared = (items, demand, open_days, days, prices, lead_times)
    plans = {
        name: build_plan(forecasts, columns, days)
        for name, columns in POLICIES.items()
    }

    # Mismo pronóstico honesto, pero creyendo los días que promete el proveedor.
    promised = {s: (SUPPLIERS[s], variation) for s, (_, variation) in lead_times.items()}

    rows = []
    for scenario in range(SCENARIOS):
        result = run(scenario, *shared, plan=None, z=0)
        rows.append({"policy": "Política inicial", "level": "-",
                     "scenario": scenario, **result})
        for level, z in SERVICE_LEVELS.items():
            for name, plan in plans.items():
                result = run(scenario, *shared, plan=plan, z=z)
                rows.append({"policy": name, "level": level,
                             "scenario": scenario, **result})
            result = run(scenario, *shared[:-1], promised, plan=plans["Honesto"], z=z)
            rows.append({"policy": "Honesto, prometido", "level": level,
                         "scenario": scenario, **result})

    results = pl.DataFrame(rows)
    results.write_parquet(RESULTS)

    summary = results.group_by("policy", "level", maintain_order=True).agg(
        pl.mean("served", "served_s3", "average_stock", "lost_value")
    )
    print(f"{days[0]} a {days[-1]}, promedio de {SCENARIOS} escenarios\n")
    print(f"{'Opción':<19}{'Nivel':>6}{'Atendido':>10}{'Prov. S3':>10}"
          f"{'Inventario':>12}{'Venta perdida':>15}")
    for row in summary.sort("level", maintain_order=True).iter_rows(named=True):
        print(f"{row['policy']:<19}{row['level']:>6}{row['served']:>10.1%}"
              f"{row['served_s3']:>10.1%}{row['average_stock']:>12,.0f}"
              f"{'£' + format(row['lost_value'], ',.0f'):>15}")

    print("\nHonesto menos con fuga, en el mismo escenario:")
    for level in SERVICE_LEVELS:
        pair = results.filter(pl.col("level") == level).pivot(
            "policy", index="scenario", values=["served", "average_stock"]
        )
        served = pair["served_Honesto"] - pair["served_Con fuga"]
        stock = pair["average_stock_Honesto"] - pair["average_stock_Con fuga"]
        print(f"  {level}: demanda atendida {served.mean() * 100:+.1f} puntos "
              f"(de {served.min() * 100:+.1f} a {served.max() * 100:+.1f}), "
              f"inventario {stock.mean():+,.0f} piezas")


if __name__ == "__main__":
    main()