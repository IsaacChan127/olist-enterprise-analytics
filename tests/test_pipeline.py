"""Black-box acceptance tests. Each case gets private input and output folders."""

import csv
import hashlib
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CLI = Path(__file__).resolve().parents[1] / "pipeline.py"
ITEM_FIELDS = "order_id order_item_id product_id seller_id price freight_value"
ITEMS = [
    ("o1", 1, "p1", "s1", "10.10", "0.01"),
    ("o1", 2, "p2", "s2", "20.20", "0.02"),
    ("o2", 1, "p1", "s1", "0.03", "0.00"),
]


class PipelineTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "incoming files"
        self.source.mkdir()
        self.dest = self.root / "results"

    def write(self, name, fields, rows):
        path = self.source / name
        with path.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(fields.split())
            writer.writerows(rows)
        return path

    def execute(self, expected=0):
        result = subprocess.run(
            [sys.executable, str(CLI), "--input", str(self.source), "--output", str(self.dest)],
            cwd=self.root, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)

    def report(self):
        self.assertTrue((self.dest / "warehouse.sqlite").is_file())
        html = (self.dest / "dashboard.html").read_text(encoding="utf-8")
        self.assertIn("<html", html.lower())
        return json.loads((self.dest / "report.json").read_text(encoding="utf-8"))

    def fetch(self, sql):
        db = sqlite3.connect(self.dest / "warehouse.sqlite")
        try:
            return db.execute(sql).fetchall()
        finally:
            db.close()

    def subset(self):
        # Simulate the three files in the initial supplier delivery.
        self.write("customers.csv", "customer_id customer_unique_id customer_zip_code_prefix",
                   [("c1", "u1", "01234"), ("c2", "u1", "01234")])
        self.write("products.csv", "product_id product_category_name",
                   [("p1", "  café  "), ("p2", "")])
        return self.write("order lines.csv", ITEM_FIELDS, ITEMS)

    @staticmethod
    def kpis(report):
        return {k["label"]: k["value"] for k in report["metrics"]["kpis"]}

    def test_partial_delivery_cleaning_and_rerun(self):
        items = self.subset()
        (self.source / ".gitkeep").touch()
        (self.source / "folder").mkdir()
        (self.source / "renamed.csv").write_bytes(items.read_bytes())
        before = {f.name: f.read_bytes() for f in self.source.iterdir() if f.is_file()}
        self.execute()
        first = self.report()
        self.assertCountEqual([f["status"] for f in first["files"]],
                              ["loaded"] * 3 + ["duplicate"])
        self.assertEqual(first["metrics"]["tables"], {"items": 3, "products": 2, "customers": 2})
        self.assertEqual(self.kpis(first)["Customers"], 1)
        self.assertEqual(self.kpis(first)["Orders with items"], 2)
        self.assertIsNone(self.kpis(first).get("Payments"))
        self.assertEqual(self.fetch("SELECT DISTINCT customer_zip_code_prefix FROM customers"),
                         [("01234",)])
        self.assertEqual(self.fetch("SELECT product_category_name FROM products ORDER BY product_id"),
                         [("café",), (None,)])
        category = next(p for p in first["profiles"]
                        if p["table"] == "products" and p["column"] == "product_category_name")
        self.assertEqual(category["missing"], 1)
        self.execute()
        self.assertEqual(self.report()["metrics"], first["metrics"])
        self.assertEqual(self.fetch("SELECT COUNT(*) FROM items"), [(3,)])
        self.assertEqual(before, {f.name: f.read_bytes() for f in self.source.iterdir() if f.is_file()})

    def test_all_nine_sources_avoid_many_to_many_inflation(self):
        self.subset()
        self.write("orders.csv", "order_id customer_id order_status order_purchase_timestamp "
                   "order_delivered_customer_date order_estimated_delivery_date", [
                       ("o1", "c1", "delivered", "2018-01-01 08:00:00",
                        "2018-01-02 17:00:00", "2018-01-02 00:00:00"),
                       ("o2", "c2", "delivered", "2018-01-02 08:00:00",
                        "2018-01-05 09:00:00", "2018-01-04 00:00:00"),
                   ])
        self.write("payments.csv", "order_id payment_sequential payment_type payment_value", [
            ("o1", 1, "voucher", "10.00"), ("o1", 2, "credit_card", "20.33"),
            ("o2", 1, "credit_card", "0.03"),
        ])
        self.write("reviews.csv", "review_id order_id review_score review_comment_message",
                   [("r1", "o1", 3, "line 1,\nline 2"), ("r2", "o1", 5, ""), ("r3", "o2", 1, "")])
        self.write("sellers.csv", "seller_id seller_state", [("s1", "SP"), ("s2", "RJ")])
        self.write("geo.csv", "geolocation_zip_code_prefix geolocation_lat geolocation_lng",
                   [("01234", "-23.5", "-46.6"), ("01234", "-23.51", "-46.6")])
        self.write("translations.csv", "product_category_name product_category_name_english",
                   [("café", "coffee")])
        self.execute()
        report = self.report()
        self.assertEqual(len(report["metrics"]["tables"]), 9)
        kpis = self.kpis(report)
        self.assertEqual(kpis["Merchandise"], 30.33)
        self.assertEqual(kpis["Freight"], 0.03)
        self.assertEqual(kpis["Payments"], 30.36)
        self.assertEqual(kpis["Review score"], 3)
        self.assertEqual(kpis["Late deliveries"], 50)
        self.assertEqual(self.fetch("SELECT order_id, merchandise_cents, freight_cents, "
                                    "payment_cents, avg_score FROM v_order_summary ORDER BY order_id"),
                         [("o1", 3030, 3, 3033, 4), ("o2", 3, 0, 3, 1)])

    def test_bad_files_isolated_without_partial_rows(self):
        self.write("products.csv", "product_id", [("p1",)])
        self.write("broken.csv", ITEM_FIELDS, [ITEMS[0], ("o2", 1, "p1", "s1", "oops", "0")])
        self.write("unknown.csv", "something else", [("a", "b")])
        (self.source / "invalid.csv").write_bytes(b"product_id\n\xff\xfe")
        (self.source / "empty.csv").touch()
        (self.source / "unrelated.txt").write_text("hello", encoding="utf-8")
        self.execute(expected=2)
        report = self.report()
        self.assertEqual(report["metrics"]["tables"], {"products": 1})
        rejected = [f for f in report["files"] if f["status"] == "quarantined"]
        self.assertEqual(len(rejected), 5)
        self.assertTrue(all(f["reason"] for f in rejected))
        self.assertEqual(self.fetch("SELECT name FROM sqlite_master WHERE name='items'"), [])

    def test_replacing_snapshot_removes_stale_rows(self):
        self.write("lines.csv", ITEM_FIELDS, ITEMS)
        self.execute()
        self.write("lines.csv", ITEM_FIELDS, ITEMS[-1:])
        self.execute()
        self.assertEqual(self.fetch("SELECT order_id FROM items"), [("o2",)])
        self.assertEqual(self.kpis(self.report())["Merchandise"], 0.03)

    def test_orphan_rows_and_penny_difference_reported(self):
        self.write("lines.csv", ITEM_FIELDS, ITEMS)
        self.write("catalogue.csv", "product_id", [("p1",)])
        self.write("payments.csv", "order_id payment_sequential payment_type payment_value",
                   [("o1", 1, "voucher", "30.32"), ("o2", 1, "voucher", "0.03")])
        self.execute()
        report = self.report()
        checks = {check["label"]: check["issues"] for check in report["metrics"]["checks"]}
        self.assertEqual(checks["Items without matching products"], 1)
        self.assertEqual(checks["Payment discrepancy"], 1)
        self.assertEqual(self.fetch("SELECT SUM(merchandise_cents) FROM v_category_sales"), [(3033,)])

    def test_dashboard_escapes_untrusted_category(self):
        payload = "</script><script>alert(42)</script>"
        self.write("catalogue.csv", "product_id product_category_name", [("p1", payload)])
        self.execute()
        self.assertEqual(self.fetch("SELECT product_category_name FROM products"), [(payload,)])
        self.assertNotIn(payload, (self.dest / "dashboard.html").read_text(encoding="utf-8"))

    def test_duplicate_key_and_impossible_date_are_rejected(self):
        self.write("duplicate.csv", ITEM_FIELDS, ITEMS + [ITEMS[0]])
        self.write("orders.csv", "order_id customer_id order_status order_purchase_timestamp",
                   [("o1", "c1", "created", "2018-02-30")])
        self.write("sellers.csv", "seller_id", [("s1",)])
        self.execute(expected=2)
        report = self.report()
        self.assertEqual(report["metrics"]["tables"], {"sellers": 1})
        self.assertEqual(sum(f["status"] == "quarantined" for f in report["files"]), 2)

    def test_failed_refresh_keeps_last_success_and_preserves_bytes(self):
        path = self.write("items.csv", ITEM_FIELDS, ITEMS)
        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        self.execute()
        self.assertEqual((self.dest / "raw" / digest / "source.csv").read_bytes(), data)
        self.assertEqual(self.fetch("SELECT sha256, rows FROM audit"), [(digest, 3)])
        before = {path.name: path.read_bytes() for path in self.dest.iterdir() if path.is_file()}
        broken = b"unknown,fields\nwrong,data\n"
        path.write_bytes(broken)
        self.execute(expected=2)
        for name, previous_bytes in before.items():
            self.assertEqual((self.dest / name).read_bytes(), previous_bytes)
        bad_digest = hashlib.sha256(broken).hexdigest()
        copy = self.dest / "quarantine" / bad_digest / "source.bin"
        self.assertEqual(copy.read_bytes(), broken)

    def test_empty_directory_signals_no_data(self):
        (self.source / ".gitkeep").touch()
        self.execute(expected=2)


if __name__ == "__main__":
    unittest.main()
