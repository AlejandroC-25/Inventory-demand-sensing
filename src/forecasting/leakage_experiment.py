"""Mide cuánto se infla un pronóstico cuando las features tienen fuga temporal.

Se comparan dos modelos idénticos; solo cambian las features:
- honesto: usa lo que se sabía el domingo anterior.
- con fuga: sus promedios incluyen la semana que quiere predecir.
"""

from pathlib import Path

import duckdb
import polars as pl
from sklearn.ensemble import HistGradientBoostingRegressor

ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / "data" / "warehouse.duckdb"
OUTPUT = ROOT / "data" / "gold" / "forecasts.parquet"

TEST_WEEKS = 26
HISTORY_WEEKS =28    # últimas semanas, reservadas para evaluar
RETRAIN_EVERY = 4   # semanas entre un entrenamiento y otro
FEATURES = [
    "open_days", "target_month", "last_week", "mean_4w", "mean_8w",
    "median_8w", "std_8w",
]


def train(data: pl.DataFrame) -> HistGradientBoostingRegressor:
    model = HistGradientBoostingRegressor(
        loss="absolute_error",
        max_iter=100,
        learning_rate=0.05,
        max_leaf_nodes=15,
        min_samples_leaf=50,
        random_state=42,
    )
    return model.fit(data[FEATURES].to_numpy(), data["target_demand"].to_numpy())


def predict(model, data: pl.DataFrame):
    return model.predict(data[FEATURES].to_numpy()).clip(min=0)


def error(data: pl.DataFrame, column: str) -> float:
    """WAPE: piezas de error por cada pieza pedida."""
    actual = data["target_demand"]
    return (data[column] - actual).abs().sum() / actual.sum()


def main() -> None:
    order = ["target_week", "sku"]
    with duckdb.connect(str(DB), read_only=True) as con:
        honest = con.sql("select * from main_gold.demand_features").pl().sort(order)
        leaky = con.sql("select * from main_gold.demand_features_leaky").pl().sort(order)

    weeks = honest["target_week"].unique().sort().to_list()
    weeks = weeks[-(HISTORY_WEEKS + TEST_WEEKS):]
    results = []

    for start in range(0, len(weeks), RETRAIN_EVERY):
        block = weeks[start:start + RETRAIN_EVERY]
        # Se entrena solo con semanas anteriores a las que se van a predecir.
        past = pl.col("target_week") < block[0]
        now = pl.col("target_week").is_in(block)

        honest_model = train(honest.filter(past))
        leaky_model = train(leaky.filter(past))

        results.append(honest.filter(now).with_columns(
            pl.Series("honest", predict(honest_model, honest.filter(now))),
            # En la prueba, el modelo con fuga también recibe datos del futuro.
            pl.Series("leaky_reported", predict(leaky_model, leaky.filter(now))),
            # En la operación real, el futuro no existe.
            pl.Series("leaky_real", predict(leaky_model, honest.filter(now))),
        ))

    forecasts = pl.concat(results)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    forecasts.write_parquet(OUTPUT)

    first_test_week = weeks[HISTORY_WEEKS]
    forecasts = forecasts.filter(pl.col("target_week") >= first_test_week)
    print(f"Evaluación: {first_test_week} a {weeks[-1]}, {forecasts.height:,} pronósticos")
    print()
    print("Error (WAPE)                 En la prueba   En la realidad")
    leaky_reported = error(forecasts, "leaky_reported")
    print(f"Modelo con fuga              {leaky_reported:>12.1%}"
          f"   {error(forecasts, 'leaky_real'):>14.1%}")
    honest_error = error(forecasts, "honest")
    print(f"Modelo honesto               {honest_error:>12.1%}   {honest_error:>14.1%}")
    baseline = error(forecasts, "median_8w")
    print(f"Mediana de 8 semanas         {baseline:>12.1%}   {baseline:>14.1%}")


if __name__ == "__main__":
    main()