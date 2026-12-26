import hashlib
from datetime import datetime, timezone
from pathlib import Path

import polars as pl

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "data" / "raw" / "online_retail_II.xlsx"
BRONZE = ROOT / "data" / "bronze" / "online_retail"

COLUMNS = {
    "Invoice": "invoice",
    "StockCode": "stock_code",
    "Description": "description",
    "Quantity": "quantity",
    "InvoiceDate": "invoice_date",
    "Price": "price",
    "Customer ID": "customer_id",
    "Country": "country",
}


def file_hash(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def main() -> None:
    digest = file_hash(SOURCE)
    target = BRONZE / f"file_hash={digest[:12]}"
    output = target / "data.parquet"

    # Idempotencia: el mismo archivo nunca se carga dos veces.
    if output.exists():
        print(f"Este archivo ya estaba cargado: {output.relative_to(ROOT)}")
        return

    now = datetime.now(timezone.utc)
    run_id = now.strftime("%Y%m%dT%H%M%SZ")

    # Todo se lee como texto para no perder valores como la factura "C489449".
    sheets = pl.read_excel(
        SOURCE,
        sheet_id=0,
        schema_overrides={name: pl.String for name in COLUMNS},
    )

    frames = []
    for sheet_name, df in sheets.items():
        if df.columns != list(COLUMNS):
            raise ValueError(f"Columnas inesperadas en '{sheet_name}': {df.columns}")
        frames.append(
            df.rename(COLUMNS)
            .with_row_index("source_row", offset=2)  # fila real en Excel
            .with_columns(
                pl.lit(sheet_name).alias("source_sheet"),
                pl.lit(SOURCE.name).alias("source_file"),
                pl.lit(digest).alias("file_sha256"),
                pl.lit(run_id).alias("run_id"),
                pl.lit(now).alias("ingested_at"),
            )
        )

    bronze = pl.concat(frames)

    # Se escribe con nombre temporal para no dejar un archivo a medias.
    target.mkdir(parents=True, exist_ok=True)
    temporary = target / "data.parquet.tmp"
    bronze.write_parquet(temporary, compression="zstd")
    temporary.replace(output)

    print(f"Filas cargadas: {bronze.height:,}")
    print(f"Cancelaciones:  {bronze['invoice'].str.starts_with('C').sum():,}")
    print(f"Sin cliente:    {bronze['customer_id'].null_count():,}")
    print(f"Guardado en:    {output.relative_to(ROOT)}")


if __name__ == "__main__":
    main()