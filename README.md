# Olist e-commerce pipeline and delivery analysis

**Python · SQL · SQLite · HTML dashboard**

How often do late deliveries receive low ratings? This project loads 1,550,922 rows from nine public Olist CSV files, validates the data and combines payments, items and reviews at order level.

| Delivery timing | Reviewed orders | Share averaging two stars or fewer |
| --- | ---: | ---: |
| Late | 6,381 | 62.36% |
| On time | 89,443 | 9.23% |

Low ratings were **53.13 percentage points** more common among late orders. A useful next step is to compare routes with similar delivery promises and check whether delays cluster by seller. The comparison alone cannot establish causation.

**[Download the interactive dashboard](https://github.com/IsaacChan127/olist-enterprise-analytics/raw/refs/heads/main/examples/dashboard.html)** and open the saved HTML file in a browser. It works offline and contains aggregate results from the public dataset.

[Pipeline](pipeline.py) · [Data validation](olist/load.py) · [SQL analysis](olist/metrics.py) · [Tests](tests) · [Delivery risk model](train.py)

## Reproduce the analysis

Use Python 3.11 or 3.12. The core pipeline uses only the standard library. Run these commands from the repository root in Windows PowerShell.

```powershell
python pipeline.py --download
python verify_snapshot.py
Start-Process .\output\dashboard.html
```

On macOS or Linux, replace the final command with `open output/dashboard.html` or `xdg-open output/dashboard.html`. Run `python -m unittest discover -v` to test the pipeline without downloading any data.

The first run retrieves [Olist's Brazilian E-Commerce Public Dataset](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) from Kaggle. Credit to Olist. See the source page for data licensing and attribution. The nine extracted files must match the SHA-256 fingerprints in olist/snapshot.json. A changed download or cache fails verification. Retain your original data and review differences before changing the manifest.

### Use your own export

Put unzipped Olist CSVs directly in data/incoming, or pass the path to an existing directory.

```powershell
python pipeline.py --input "$HOME\olist-enterprise-analytics\data\incoming" --output local-results
Start-Process .\local-results\dashboard.html
```

Keep custom outputs outside Git or ignore them. The default output directory is ignored. Each run replaces its previous snapshot. Use separate output folders for different analyses. Run one writer at a time and close database viewers before rebuilding. The three files customers, order items and products support catalogue, location and item metrics. Orders connect buyers to purchases. Missing tables are listed and dependent measures omitted.

## Public dataset summary

| Measure | Result |
|---|---:|
| Source rows across 9 tables | 1,550,922 |
| Orders across all statuses | 99,441 |
| Distinct customer identities | 96,096 |
| Merchandise including cancelled orders, excluding shipping | R$ 13,591,643.70 |
| Freight | R$ 2,251,909.54 |
| Payments recorded | R$ 16,008,872.12 |
| Late among delivered orders with both dates | 6.77% |

Payment sums differ from merchandise plus freight on 576 of 98,665 matched orders. Do not label these differences as losses. Review adjustments and payment histories. The independent check reads the CSVs with Decimal and compares them with the report.

## How the pipeline works

1. olist/download.py verifies the public snapshot. Local runs skip the network.
2. olist/load.py identifies tables from headers, trims fields, maps blanks to NULL and preserves identifiers as text. It validates required fields, keys, money and dates. One bad record rolls back the file. Dotfiles, links and directories are ignored. Identical CSVs load once. For conflicting snapshots the first valid file alphabetically wins and later versions are quarantined. Files are never moved from the input folder.
3. output/raw and output/quarantine store immutable-by-convention copies by SHA-256. Query audit in output/warehouse.sqlite for lineage. Clean source tables preserve canonical names. olist/metrics.py sums integer cents per order before joining items, payments and reviews to avoid multiplying amounts.
4. output/report.json and output/dashboard.html contain the business overview, checks, column profiles and file audit. Charts switch to tables. Keep reports private when working with private data.
5. Exit 0 means loaded without rejected files. Quality flags are advisory. Exit 2 means a partial refresh with rejected files or no accepted data. When all inputs fail, prior reports stay in place and the console explains failures. Other exceptions indicate pipeline failure. Outputs are replaced individually after calculation. A filesystem error during publication can leave mixed versions. Rerun after resolving it.

### SQL investigation

Open output/warehouse.sqlite in DBeaver with the SQLite driver. With all nine tables loaded, run

```sql
SELECT * FROM v_delivery_reviews;

SELECT order_id, order_status, payment_cents - merchandise_cents - freight_cents AS gap_cents
FROM v_order_summary
WHERE payment_cents <> merchandise_cents + freight_cents
ORDER BY abs(gap_cents) DESC LIMIT 20;
```

## Optional machine learning experiment

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-ml.txt
.\.venv\Scripts\python.exe train.py output/warehouse.sqlite
```

See examples/model_metrics.json for the measured run. Holdout purchases begin 24 May 2018. Training uses 71,189 deliveries and withholds 5,702 earlier purchases whose outcomes or promises extend to the cutoff. The holdout contains 19,579 deliveries. State, weekday and promised lead time are assumed known at checkout. The logistic model improves ROC AUC from 0.500 to 0.688 but worsens Brier loss from 0.03494 to 0.03634. Investigate calibration and later cohorts before operational use. The experiment evaluates delivered orders only. Rebuilding removes the previous model_metrics.json in that output folder.

This is a local, single-writer snapshot pipeline. It does not stream live orders or deploy a prediction service.
