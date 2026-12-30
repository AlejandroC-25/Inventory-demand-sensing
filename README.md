# Inventory Demand Sensing

A local data pipeline that turns messy retail and warehouse files into a daily inventory, and flags the days it should not be trusted.

Real sales data feeds an inventory simulator, which writes source files with errors injected on purpose. Because every error is logged in an answer key, the pipeline can be graded instead of just assumed to work. The clean data then answers a second question: what does it cost when a forecast accidentally sees the future?

**[See the interactive results](https://alejandroc-25.github.io/Inventory-demand-sensing/)**

## Results

**Pipeline**

| Check | Result |
|---|---|
| Injected movement errors detected | 2,581 of 2,581, with no false alarms |
| Missing daily files detected | 2 of 2 |
| Daily inventory exactly right, without stock counts | 28.2% |
| Daily inventory exactly right, after reconciling with counts | 99.47% |
| Remaining wrong rows flagged as unreliable | 388 of 388 |

Two missing files out of 604 were enough to break most of the inventory, because stock is cumulative and an error carries forward. Weekly counts limit the damage to a few days, and those days are flagged with `is_estimated`.

**Forecast error (WAPE, lower is better)**

| Model | Reported in testing | In real operation |
|---|---|---|
| Leaky model | 42.8% | 54.5% |
| Honest model | 51.8% | 51.8% |
| 8-week median | 53.1% | 53.1% |

Both models are identical. The leaky one uses averages that include the week being predicted, a one-line difference in SQL. It looked best in testing and was worst in practice.

**What it changed in the warehouse**

| Purchasing rule | Demand served | Late supplier's products | Average stock |
|---|---|---|---|
| Initial policy | 85.7% | 75.9% | 35,946 |
| Honest model, promised delivery times | 88.9% | 84.2% | 39,047 |
| Leaky model, measured delivery times | 89.4% | 87.7% | 41,851 |
| 8-week median, measured delivery times | 89.6% | 88.5% | 40,482 |
| Honest model, measured delivery times | 89.9% | 88.3% | 41,672 |

Averages of 20 delivery scenarios over 26 weeks, with safety stock set for 95% in all but the initial policy.

Leakage badly distorted the reported accuracy but cost only about half a point of demand served. For the supplier that started delivering late, safety stock and measured delivery times mattered far more than the choice of model.

## How it works

```mermaid
flowchart LR
    A[Online Retail II<br/>real sales] --> B[Bronze<br/>raw copy]
    B --> C[Silver: sales<br/>typed, classified]
    C --> D[Inventory simulator]
    D --> E[Source files<br/>with injected errors]
    D --> K[Answer key]
    E --> F{Data contract}
    F -->|valid| G[Bronze]
    F -->|invalid| Q[Quarantine]
    G --> H[Silver: movements<br/>and daily inventory]
    H --> S[Scoring]
    K --> S
    C --> I[Gold: weekly features]
    I --> J[Forecasts]
    J --> L[Purchasing test]
```

- **Bronze** keeps every source file as it arrived, stored as text, with its origin and load time.
- **Silver** fixes types, removes duplicates, converts units and reconciles inventory. It can always be rebuilt from Bronze.
- **Gold** holds weekly demand and features built only from data available at the time. A dbt test recalculates them and fails if any future data slips in.

## What is real and what is simulated

| Real | Simulated |
|---|---|
| Sales, cancellations, products and dates | Stock levels, purchase orders, suppliers and lead times |
| Data quality problems in the sales file | Errors injected into the warehouse files |

The simulator covers 100 products over 739 days. One supplier starts delivering late in 2011.

## Problems it handles

**In the real sales data**
- 22,523 rows repeated across the two Excel sheets.
- Automatic type detection silently blanks 19,500 invoice numbers, including every cancellation, while the row count still looks correct. Everything is read as text instead.
- Cancellations have no link to the original sale. Matching by customer, product and date recovers 85% of them, or 94% of the cancelled units.
- An 80,995-unit order was cancelled 12 minutes later. Without matching, it would count as demand.

**In the simulated warehouse files**

| Problem | How it is resolved |
|---|---|
| Late records | Added to the day they happened |
| Duplicates | One copy is kept |
| Corrections | The latest version wins |
| Quantities in cases | Converted to units |
| Cases labelled as units | Found by comparing receipts with purchase orders |
| Renamed column | File is quarantined until a person approves the change |
| Missing files | Detected with the store's calendar, then reconciled with counts |

## Run it

Requires Python 3.12 and Git. The commands below are for Windows PowerShell.

1. Clone the repo and install the packages:

```powershell
git clone https://github.com/AlejandroC-25/Inventory-demand-sensing.git
cd Inventory-demand-sensing
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

2. Download [Online Retail II](https://archive.ics.uci.edu/dataset/502/online+retail+ii), unzip it, and save it as `data/raw/online_retail_II.xlsx`.

3. Load the sales and build the tables the simulator needs:

```powershell
.venv\Scripts\python src/ingestion/load_bronze.py
cd dbt
..\.venv\Scripts\dbt build --select +selected_skus
cd ..
```

4. Simulate the warehouse and load its files:

```powershell
.venv\Scripts\python src/simulator/simulate.py
.venv\Scripts\python src/simulator/make_source_files.py
.venv\Scripts\python src/ingestion/load_simulated.py
```

5. Build everything, run the tests and score the pipeline:

```powershell
cd dbt
..\.venv\Scripts\dbt build
cd ..
.venv\Scripts\python src/score_errors.py
.venv\Scripts\python src/score_inventory.py
```

6. Run the forecast experiment and rebuild the results page:

```powershell
.venv\Scripts\python src/forecasting/leakage_experiment.py
.venv\Scripts\python src/simulator/compare_policies.py
.venv\Scripts\python src/dashboard/build.py
```

The simulation uses a fixed seed. Matching runs print the fingerprints `cfc7909765e4` (simulation) and `6ea4669386fa` (source files).

## Project structure

```
src/
  ingestion/    Loads files into Bronze and checks data contracts
  simulator/    Simulates inventory, injects errors, tests purchasing rules
  forecasting/  Compares forecasts with and without leakage
  dashboard/    Builds the results page
  score_*.py    Grades the pipeline against the answer key
dbt/
  models/       Staging, Silver and Gold tables
  tests/        Business rules, such as inventory matching the counts
docs/           Results page, published with GitHub Pages
data/           Local only, not included in the repo
```

Code comments and console output are in Spanish.

## Limitations

- Most injected errors leave a clear signal, such as a second version or a later date. Perfect detection here should not be read as a general result.
- Simulated stock counts are always correct. Real counts also contain mistakes.
- Cancellation matching is an inference: the source data does not say which sale was cancelled.
- Sales are treated as true demand, although the original store may have had stockouts that were never recorded.
- Products were chosen because they sold throughout the whole period, which favors products that survived.
- The purchasing test varies deliveries but uses a single 26-week period of demand.
- A 95% safety stock setting served about 90% of demand. The standard formula assumes normally distributed demand, and a few very large orders break that assumption.

## Tech stack

Python, Polars, DuckDB, dbt, Parquet, scikit-learn and plain JavaScript for the charts.

## Data source

Chen, D. (2012). *Online Retail II* [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C5CG6D. Licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

---

Built by Alejandro C.