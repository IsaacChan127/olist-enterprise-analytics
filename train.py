"""Optional chronological evaluation of late delivery risk for Olist."""
import argparse
import json
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

import sklearn
from sklearn.feature_extraction import DictVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.pipeline import make_pipeline


def evaluate(db):
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not {"orders", "customers"} <= tables:
        raise ValueError("Load both orders and customers before training.")
    # Fix split from purchase dates alone. No delivery labels influence the date.
    purchases = [r[0] for r in db.execute("""
        SELECT date(order_purchase_timestamp) AS day FROM orders
        WHERE day IS NOT NULL ORDER BY day
    """)]
    if not purchases:
        raise ValueError("No dated purchases found.")
    cutoff = date.fromisoformat(purchases[len(purchases) * 4 // 5])
    train, test = [], []
    withheld = 0
    for placed, promised, actual, state in db.execute("""
        SELECT date(o.order_purchase_timestamp), date(o.order_estimated_delivery_date),
               date(o.order_delivered_customer_date), coalesce(c.customer_state,'unknown')
        FROM orders o LEFT JOIN customers c ON c.customer_id = o.customer_id
        WHERE o.order_status = 'delivered'
        ORDER BY o.order_purchase_timestamp, o.order_id
    """):
        if not placed or not promised or not actual or min(promised, actual) < placed:
            continue
        placed, promised, actual = map(date.fromisoformat, (placed, promised, actual))
        # Keep only pre-cutoff training examples with matured promises and known outcomes.
        if placed < cutoff and max(promised, actual) >= cutoff:
            withheld += 1
            continue
        features = {
            "state": state,
            "weekday": str(placed.weekday()),
            "promise_weeks": (promised - placed).days / 7,
        }
        subset = train if placed < cutoff else test
        subset.append((features, int(actual > promised)))

    for name, rows in [("training", train), ("holdout", test)]:
        if len(rows) < 100 or len({label for _, label in rows}) < 2:
            raise ValueError(f"Need at least 100 eligible {name} rows with both outcomes.")
    x_train, y_train = zip(*train)
    x_test, y_test = zip(*test)
    model = make_pipeline(DictVectorizer(), LogisticRegression(max_iter=500))
    model.fit(x_train, y_train)
    predictions = model.predict_proba(x_test)[:, 1]
    base_rate = sum(y_train) / len(train)

    def score(p):
        return {
            "roc_auc": float(roc_auc_score(y_test, p)),
            "average_precision": float(average_precision_score(y_test, p)),
            "brier_loss": float(brier_score_loss(y_test, p)),
        }

    return {
        "sklearn": sklearn.__version__,
        "target": "Delivered after the promised calendar date, among delivered orders only",
        "features": list(x_train[0]),
        "split": "80th percentile purchase day, inclusive for holdout",
        "holdout_start": cutoff.isoformat(),
        "total_orders": db.execute("SELECT count(*) FROM orders").fetchone()[0],
        "train_count": len(train),
        "withheld_at_cutoff": withheld,
        "holdout_count": len(test),
        "train_late_rate": base_rate,
        "holdout_late_rate": sum(y_test) / len(test),
        "constant_train_rate": score([base_rate] * len(test)),
        "logistic_regression": score(predictions),
        "interpretation": "Higher ROC AUC and average precision, lower Brier loss are better.",
        "limitations": (
            "Assumes the estimate and state were recorded at checkout. Excludes missing or "
            "inconsistent dates, cancellations and unresolved deliveries. The last cohort may "
            "underrepresent late deliveries. This single historical split tests ranking and "
            "probability accuracy, not operational impact."
        ),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("warehouse", type=Path)
    path = parser.parse_args().warehouse.resolve()
    output = path.with_name("model_metrics.json")
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as conn:
            result = evaluate(conn)
        result["warehouse_modified_ns"] = path.stat().st_mtime_ns
        payload = json.dumps(result, indent=2, allow_nan=False)
        output.write_text(payload + "\n", encoding="utf-8")
        print(payload)
        print(f"Saved {output}")
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.error(str(error))
