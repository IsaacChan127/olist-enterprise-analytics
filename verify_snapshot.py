"""Independent, full-data acceptance check using CSV + Decimal, outside SQLite."""
import argparse
import csv
import json
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

from olist.download import verify


def check(actual, expected, name):
    if actual != expected:
        raise ValueError(f"{name} mismatch: {actual} vs {expected}")
    print(f"OK {name}: {actual}")


def verify_report(source, output):
    verify(source)
    report = json.loads((output / "report.json").read_text(encoding="utf-8"), parse_float=Decimal)
    metrics = report["metrics"]
    kpi = {k["label"]: k["value"] for k in metrics["kpis"]}
    check(len(metrics["tables"]), 9, "sources")
    check(sum(metrics["tables"].values()), 1550922, "rows")
    check(kpi["Orders"], 99441, "orders")
    invoiced, paid = defaultdict(Decimal), defaultdict(Decimal)
    merchandise = freight = Decimal(0)
    with (source / "olist_order_items_dataset.csv").open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            item, shipping = Decimal(row["price"]), Decimal(row["freight_value"])
            invoiced[row["order_id"]] += item + shipping
            merchandise += item
            freight += shipping
    with (source / "olist_order_payments_dataset.csv").open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            paid[row["order_id"]] += Decimal(row["payment_value"])
    check(kpi["Merchandise"], merchandise, "merchandise BRL")
    check(kpi["Freight"], freight, "freight BRL")
    check(kpi["Payments"], sum(paid.values()), "payments BRL")
    matched = invoiced.keys() & paid.keys()
    gaps = sum(paid[key] != invoiced[key] for key in matched)
    row = next(r for r in metrics["checks"] if r["label"] == "Payment discrepancy")
    check(row["total"], len(matched), "matched orders")
    check(row["issues"], gaps, "differences")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path("data/kaggle"))
    parser.add_argument("--output", type=Path, default=Path("output"))
    args = parser.parse_args()
    verify_report(args.input, args.output)
