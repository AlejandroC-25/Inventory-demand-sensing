"""Carga los archivos simulados a Bronze y aparta los que no cumplen el contrato."""

import shutil
from datetime import datetime, timezone
from pathlib import Path

import polars as pl

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw" / "simulated"
BRONZE = ROOT / "data" / "bronze"
QUARANTINE = ROOT / "data" / "quarantine"

# Columnas que debe traer cada archivo, en este orden.
CONTRACTS = {
    "wms_movements": [
        "event_id", "version", "sku", "movement_type", "quantity", "uom",
        "event_date", "available_at",
    ],
    "purchase_orders": [
        "po_id", "supplier_id", "sku", "quantity", "order_date",
        "promised_eta", "received_date", "version", "available_at",
    ],
    "inventory_counts": ["sku", "count_date", "counted_quantity", "available_at"],
    "products": ["sku", "supplier_id", "units_per_case"],
    "suppliers": ["supplier_id", "supplier_name", "promised_lead_time"],
}

# Cambios de nombre ya revisados por una persona, archivo por archivo.
APPROVED_RENAMES = {
    "po_2011-06.csv": {"expected_date": "promised_eta"},
}


def find_files(table: str) -> list[Path]:
    """Unas tablas vienen en una carpeta con muchos archivos; otras, en uno solo."""
    folder = RAW / table
    return sorted(folder.glob("*.csv")) if folder.is_dir() else [RAW / f"{table}.csv"]


def load_table(table: str) -> None:
    loaded = skipped = rejected = 0

    for path in find_files(table):
        output = BRONZE / table / f"{path.stem}.parquet"
        quarantined = QUARANTINE / table / path.name

        if output.exists():
            skipped += 1
            continue

        df = pl.read_csv(path, infer_schema=False)  # todo como texto
        df = df.rename(APPROVED_RENAMES.get(path.name, {}))

        if df.columns != CONTRACTS[table]:
            quarantined.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(path, quarantined)
            missing = set(CONTRACTS[table]) - set(df.columns)
            unexpected = set(df.columns) - set(CONTRACTS[table])
            print(f"RECHAZADO {path.name}: falta {missing}, sobra {unexpected}")
            rejected += 1
            continue

        output.parent.mkdir(parents=True, exist_ok=True)
        df.with_columns(
            pl.lit(path.name).alias("source_file"),
            pl.lit(datetime.now(timezone.utc)).alias("ingested_at"),
        ).write_parquet(output)
        quarantined.unlink(missing_ok=True)  # ya se resolvió
        loaded += 1

    print(f"{table}: {loaded} cargados, {skipped} ya estaban, {rejected} rechazados")


if __name__ == "__main__":
    for table in CONTRACTS:
        load_table(table)