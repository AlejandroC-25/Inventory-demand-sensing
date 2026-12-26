"""Convierte la verdad simulada en los archivos que recibiría un pipeline real.

Agrega errores a propósito y guarda aparte cuáles fueron. El pipeline nunca
debe leer data/simulated: es la clave de respuestas.
"""

import hashlib
import random
import shutil
from collections import Counter, defaultdict
from datetime import timedelta
from pathlib import Path

import polars as pl

ROOT = Path(__file__).resolve().parents[2]
TRUTH = ROOT / "data" / "simulated" / "truth"
OUTPUT = ROOT / "data" / "raw" / "simulated"

SEED = 42
LATE_RATE = 0.03
DUPLICATE_RATE = 0.01
CORRECTION_RATE = 0.005
CASE_RATE = 0.20              # solo entradas: cajas bien declaradas
UNDECLARED_CASE_RATE = 0.02   # solo entradas: cajas declaradas como piezas
MISSING_FILES = 2

SUPPLIER_NAMES = {
    "S1": ("Northwind Supply", 5),
    "S2": ("Harbour Goods", 7),
    "S3": ("Eastern Crafts", 10),
    "S4": ("Meridian Trading", 14),
    "S5": ("Pacific Wholesale", 21),
}

MOVEMENTS = {
    "receipts": "receipt",
    "returns": "return",
    "sales": "sale",
    "losses": "loss",
}


def build_movements(truth, case_sizes, open_days):
    rng = random.Random(SEED)
    last = open_days[-1]
    missing = set(rng.sample(open_days[30:-30], MISSING_FILES))
    usable_days = [day for day in open_days if day not in missing]

    def later(day, low, high):
        """Siguiente día con archivo después de una espera al azar."""
        target = day + timedelta(days=rng.randint(low, high))
        return next(d for d in usable_days if d >= target)

    files = defaultdict(list)
    errors = []
    number = 0

    for row in truth.sort("date", "sku").iter_rows(named=True):
        day, sku = row["date"], row["sku"]
        events = [(kind, row[column]) for column, kind in MOVEMENTS.items()]
        if day == open_days[0]:
            events.insert(0, ("opening_balance", row["opening_stock"]))

        for kind, quantity in events:
            if quantity == 0:
                continue
            number += 1
            event_id = f"M{number:06d}"
            draw = rng.random()
            error = None

            def add(qty, uom="EA", version=1, available=day):
                files[available].append(
                    (event_id, version, sku, kind, qty, uom, day, available)
                )

            # Cada evento recibe como máximo un error.
            if day in missing:
                error = "missing_file"
            elif kind == "opening_balance" or day > last - timedelta(days=20):
                add(quantity)
            elif kind == "receipt" and draw < CASE_RATE:
                error = "declared_case"
                add(quantity // case_sizes[sku], uom="CASE")
            elif kind == "receipt" and draw < CASE_RATE + UNDECLARED_CASE_RATE:
                error = "undeclared_case"
                add(quantity // case_sizes[sku])
            elif kind != "receipt" and draw < LATE_RATE:
                error = "late"
                add(quantity, available=later(day, 1, 10))
            elif kind != "receipt" and draw < LATE_RATE + DUPLICATE_RATE:
                error = "duplicate"
                add(quantity)
                add(quantity)
            elif kind != "receipt" and (
                draw < LATE_RATE + DUPLICATE_RATE + CORRECTION_RATE
            ):
                error = "correction"
                add(quantity + rng.randint(1, 10))
                add(quantity, version=2, available=later(day, 1, 7))
            else:
                add(quantity)

            if error:
                errors.append((event_id, error, sku, day, kind, quantity))

    schema = [
        "event_id", "version", "sku", "movement_type", "quantity", "uom",
        "event_date", "available_at",
    ]
    frames = {
        f"wms_movements/wms_{day}.csv": pl.DataFrame(rows, schema=schema, orient="row")
        for day, rows in sorted(files.items())
    }
    error_log = pl.DataFrame(
        errors,
        schema=["event_id", "error_type", "sku", "event_date", "movement_type",
                "true_quantity"],
        orient="row",
    )
    return frames, error_log, sorted(missing), number


def build_purchase_orders(orders, open_days):
    """Versión 1 al comprar; versión 2 cuando la mercancía llega."""
    rows = []
    for row in orders.iter_rows(named=True):
        base = (row["po_id"], row["supplier_id"], row["sku"], row["quantity"],
                row["order_date"], row["promised_eta"])
        rows.append((*base, None, 1, row["order_date"]))
        received = next((d for d in open_days if d >= row["actual_eta"]), None)
        if received:
            rows.append((*base, received, 2, received))

    table = pl.DataFrame(
        rows,
        schema={
            "po_id": pl.String, "supplier_id": pl.String, "sku": pl.String,
            "quantity": pl.Int64, "order_date": pl.Date, "promised_eta": pl.Date,
            "received_date": pl.Date, "version": pl.Int64, "available_at": pl.Date,
        },
        orient="row",
    ).sort("available_at", "po_id", "version")

    frames = {}
    for (month,), frame in table.group_by(
        pl.col("available_at").dt.strftime("%Y-%m"), maintain_order=True
    ):
        # Un mes, el proveedor del sistema cambia el nombre de una columna.
        if month == "2011-06":
            frame = frame.rename({"promised_eta": "expected_date"})
        frames[f"purchase_orders/po_{month}.csv"] = frame
    return frames


def build_counts(truth):
    """Conteo físico al cierre del último día abierto de cada semana."""
    return (
        truth.filter("is_open")
        .with_columns(pl.col("date").dt.truncate("1w").alias("week"))
        .filter(pl.col("date") == pl.col("date").max().over("week"))
        .select(
            "sku",
            pl.col("date").alias("count_date"),
            pl.col("closing_stock").alias("counted_quantity"),
            pl.col("date").alias("available_at"),
        )
        .sort("count_date", "sku")
    )


def main() -> None:
    truth = pl.read_parquet(TRUTH / "truth_daily.parquet")
    orders = pl.read_parquet(TRUTH / "purchase_orders.parquet")
    products = pl.read_parquet(TRUTH / "products.parquet")
    open_days = truth.filter("is_open")["date"].unique().sort().to_list()
    case_sizes = dict(products.select("sku", "units_per_case").iter_rows())

    files, errors, missing, total = build_movements(truth, case_sizes, open_days)
    movement_files = len(files)
    files |= build_purchase_orders(orders, open_days)
    files["inventory_counts.csv"] = build_counts(truth)
    files["products.csv"] = products.select("sku", "supplier_id", "units_per_case")
    files["suppliers.csv"] = pl.DataFrame(
        [(key, *value) for key, value in SUPPLIER_NAMES.items()],
        schema=["supplier_id", "supplier_name", "promised_lead_time"],
        orient="row",
    )

    # Se regenera todo para no mezclar archivos de corridas distintas.
    if OUTPUT.exists():
        shutil.rmtree(OUTPUT)
    fingerprint = hashlib.sha256()
    for name, frame in files.items():
        path = OUTPUT / name
        path.parent.mkdir(parents=True, exist_ok=True)
        content = frame.write_csv().encode()
        path.write_bytes(content)
        fingerprint.update(name.encode() + content)
    errors.write_csv(TRUTH / "injected_errors.csv")

    print(f"Movimientos reales:      {total:,}")
    print(f"Archivos de movimientos: {movement_files}")
    print(f"Archivos en total:       {len(files)}")
    print("Errores inyectados:")
    for name, count in sorted(Counter(errors["error_type"]).items()):
        print(f"  {name}: {count:,}")
    print(f"Días sin archivo: {', '.join(map(str, missing))}")
    print(f"Huella: {fingerprint.hexdigest()[:12]}")


if __name__ == "__main__":
    main()