"""Build persistent SQLite views and aggregate-only dashboard data."""
from sqlite3 import Connection


def metrics(conn: Connection) -> dict:
    """Report on one snapshot. Missing sources omit dependent metrics."""
    def scalar(sql):
        return conn.execute(sql).fetchone()[0]

    sources = ("items", "orders", "customers", "products", "sellers", "payments",
               "reviews", "translations", "geolocation")
    present = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    tables = {t: scalar(f"SELECT COUNT(*) FROM {t}") for t in sources if t in present}
    kpis, charts, checks = [], [], []

    def view(name, query):
        conn.execute(f"DROP VIEW IF EXISTS {name}")
        conn.execute(f"CREATE VIEW {name} AS {query}")

    def kpi(label, value, unit, note):
        if value is not None:
            kpis.append(dict(label=label, value=value, unit=unit, note=note))

    def chart(title, sql, note, unit="count", kind="bar"):
        rows = [dict(label=str(key or "Unknown"), value=v / 100 if unit == "BRL" else v)
                for key, v in conn.execute(sql) if v is not None]
        if rows:
            charts.append(dict(title=title, rows=rows, note=note, unit=unit, kind=kind))

    def check(label, source, condition, note):
        issues, total = conn.execute(
            f"SELECT COUNT(CASE WHEN {condition} THEN 1 END), COUNT(*) FROM {source}"
        ).fetchone()
        checks.append(dict(label=label, issues=issues, total=total, note=note))

    # Validated decimal text. Strip the point using string operations before sums.
    def cents(field):
        return (f"CAST({field} AS INTEGER)*100 + CASE WHEN instr({field}, '.') > 0 "
                f"THEN CAST(substr({field} || '00', instr({field}, '.')+1, 2) AS INTEGER) "
                "ELSE 0 END")

    # Each child view is unique by order_id, preventing repeat items × payments.
    children = []
    if "items" in tables:
        view("v_items", f"""SELECT *, {cents('price')} AS merchandise_cents,
                            {cents('freight_value')} AS freight_cents FROM items""")
        view("v_order_items", """SELECT order_id, COUNT(*) AS item_count,
             SUM(merchandise_cents) AS merchandise_cents, SUM(freight_cents) AS freight_cents
             FROM v_items GROUP BY order_id""")
        children.append("v_order_items")
        price, freight, n = conn.execute(
            "SELECT SUM(merchandise_cents), SUM(freight_cents), COUNT(DISTINCT order_id) FROM v_items"
        ).fetchone()
        kpi("Merchandise", (price or 0)/100, "BRL", "All item prices, including any cancelled orders. Excludes freight.")
        kpi("Freight", (freight or 0)/100, "BRL", "Shipping charged across all item rows.")
        kpi("Orders with items", n, "count", "Distinct order IDs in the item file.")
    if "customers" in tables:
        kpi("Customers", scalar("SELECT COUNT(DISTINCT customer_unique_id) FROM customers"),
            "count", "Distinct customer_unique_id values in the customer file.")
    if "payments" in tables:
        view("v_payments", f"SELECT *, {cents('payment_value')} AS payment_cents FROM payments")
        view("v_order_payments", """SELECT order_id, SUM(payment_cents) AS payment_cents
             FROM v_payments GROUP BY order_id""")
        children.append("v_order_payments")
        kpi("Payments", (scalar("SELECT SUM(payment_cents) FROM v_payments") or 0)/100,
            "BRL", "All payment records. Includes freight and may include cancelled orders.")
    if "reviews" in tables:
        view("v_order_reviews", """SELECT order_id, AVG(review_score) AS avg_score,
             COUNT(*) AS review_count FROM reviews GROUP BY order_id""")
        children.append("v_order_reviews")
        kpi("Review score", scalar("SELECT ROUND(AVG(review_score), 2) FROM reviews"),
            "score", "Mean across all review records on a 1–5 scale.")

    if "orders" in tables:
        joins = "".join(f" LEFT JOIN {child} USING(order_id)" for child in children)
        view("v_order_summary", """SELECT *, substr(order_purchase_timestamp,1,7) AS purchase_month,
             CASE WHEN order_status='delivered' AND order_delivered_customer_date IS NOT NULL
             AND order_estimated_delivery_date IS NOT NULL THEN
             date(order_delivered_customer_date)>date(order_estimated_delivery_date) END AS late
             FROM orders""" + joins)
        kpi("Orders", tables["orders"], "count", "All statuses in the order file.")
        kpi("Late deliveries", scalar("SELECT ROUND(100*AVG(late),2) FROM v_order_summary"),
            "%", "Delivered after the promised calendar day, among deliveries with both dates.")
        if "items" in tables:
            chart("Monthly merchandise", """SELECT purchase_month, SUM(merchandise_cents)
                  FROM v_order_summary GROUP BY 1 ORDER BY 1""",
                  "Matched orders by purchase month, all statuses. Edges may be partial.", "BRL", "trend")
        else:
            chart("Monthly orders", """SELECT substr(order_purchase_timestamp,1,7), COUNT(*)
                  FROM orders GROUP BY 1 ORDER BY 1""", "All statuses by purchase month.", "count", "trend")
        chart("Order status", "SELECT order_status, COUNT(*) FROM orders GROUP BY 1 ORDER BY 2 DESC,1",
              "All orders at the snapshot date.")
        check("Delivery before purchase", "orders",
              "julianday(order_delivered_customer_date) < julianday(order_purchase_timestamp)", "Investigate timestamp errors.")
        check("Missing delivery dates", "orders",
              "order_status='delivered' AND (order_delivered_customer_date IS NULL OR order_estimated_delivery_date IS NULL)",
              "Delivered orders omitted from the late rate, out of all orders.")
        if "customers" in tables:
            view("v_buyer_orders", """SELECT customer_unique_id, COUNT(*) AS purchases
                 FROM orders JOIN customers USING(customer_id)
                 WHERE order_status='delivered' GROUP BY 1""")
            kpi("Repeat buyers", scalar("SELECT ROUND(100*AVG(purchases>1),2) FROM v_buyer_orders"),
                "%", "Share of matched buyers with multiple delivered orders in this snapshot.")

    if {"orders", "reviews"} <= tables.keys():
        view("v_delivery_reviews", """SELECT late, COUNT(*) AS reviewed_orders,
             ROUND(AVG(avg_score),2) AS mean_score,
             ROUND(100*AVG(avg_score<=2),2) AS low_pct
             FROM v_order_summary WHERE late IS NOT NULL AND avg_score IS NOT NULL
             GROUP BY late""")
        chart("Low ratings by delivery timing", """
              SELECT CASE late WHEN 1 THEN 'Late' ELSE 'On time' END || ' (' ||
              reviewed_orders || ')', low_pct FROM v_delivery_reviews ORDER BY late DESC""",
              "Share of reviewed deliveries averaging 2 stars or less. Counts in brackets. Association alone cannot establish causality.", "%")
    if "products" in tables:
        kpi("Products", tables["products"], "count", "All catalogued product IDs.")
        check("Missing product category", "products", "product_category_name IS NULL",
              "Uncategorised products are retained.")
        category = "p.product_category_name"
        translation_join = ""
        if "translations" in tables:
            category = "COALESCE(t.product_category_name_english, p.product_category_name)"
            translation_join = " LEFT JOIN translations t USING(product_category_name)"
            check("Missing translation", "products p" + translation_join, "p.product_category_name IS NOT NULL AND t.product_category_name_english IS NULL",
                  "Products lacking an English label retain their original label.")
        if "items" in tables:
            view("v_category_sales", f"""SELECT COALESCE({category}, 'Unknown') AS category,
                 COUNT(*) AS units, SUM(merchandise_cents) AS merchandise_cents
                 FROM v_items LEFT JOIN products p USING(product_id){translation_join}
                 GROUP BY 1""")
            chart("Merchandise by category", """SELECT category, merchandise_cents
                  FROM v_category_sales ORDER BY 2 DESC,1 LIMIT 10""",
                  "Top 10 by item value. Unmatched items count towards Unknown.", "BRL")
        else:
            chart("Products by category", f"SELECT {category}, COUNT(*) FROM products p{translation_join} GROUP BY 1 ORDER BY 2 DESC,1 LIMIT 10",
                  "Top 10 categories by catalogue size.")
    if "items" in tables:
        chart("Items per order", """SELECT CASE WHEN item_count>=6 THEN '6+' ELSE CAST(item_count AS TEXT) END,
              COUNT(*) FROM v_order_items GROUP BY 1 ORDER BY 1""", "Orders grouped by number of item rows.")
    if "customers" in tables:
        if {"orders","items"} <= tables.keys():
            chart("Merchandise by destination", """SELECT customer_state, SUM(merchandise_cents)
                  FROM v_order_summary JOIN customers USING(customer_id) GROUP BY 1 ORDER BY 2 DESC,1 LIMIT 10""",
                  "Top 10 customer states among matched orders, excluding freight.", "BRL")
        chart("Customers by state", """SELECT customer_state, COUNT(DISTINCT customer_unique_id)
              FROM customers GROUP BY 1 ORDER BY 2 DESC,1 LIMIT 10""",
              "Top 10 states. A customer may appear in more than one state.")
    if "payments" in tables:
        chart("Payment methods", """SELECT payment_type, SUM(payment_cents)
              FROM v_payments GROUP BY 1 ORDER BY 2 DESC,1""", "Total paid by method.", "BRL")
        if "items" in tables:
            check("Payment discrepancy", "v_order_items JOIN v_order_payments USING(order_id)",
                  "payment_cents <> merchandise_cents+freight_cents",
                  "Matched orders where payments differ from items plus freight by at least one cent.")
    if "reviews" in tables:
        chart("Review distribution", "SELECT review_score, COUNT(*) FROM reviews GROUP BY 1 ORDER BY 1",
              "Each review contributes once.")
    if "sellers" in tables:
        kpi("Sellers", tables["sellers"], "count", "Distinct seller IDs in the seller file.")
        chart("Sellers by state", "SELECT seller_state, COUNT(*) FROM sellers GROUP BY 1 ORDER BY 2 DESC,1 LIMIT 10",
              "Top 10 states by registered sellers.")
    if "geolocation" in tables:
        kpi("Postal prefixes", scalar("SELECT COUNT(DISTINCT geolocation_zip_code_prefix) FROM geolocation"),
            "count", "Distinct prefixes. Multiple coordinates per prefix are expected.")
        check("Invalid coordinates", "geolocation",
              "ABS(geolocation_lat)>90 OR ABS(geolocation_lng)>180", "Outside geographic bounds.")
    if "translations" in tables and "products" not in tables:
        kpi("Translations", tables["translations"], "count", "Product category mappings.")

    for child, parent, key in [
        ("items", "products", "product_id"), ("items", "sellers", "seller_id"),
        ("orders", "customers", "customer_id"), ("items", "orders", "order_id"),
        ("payments", "orders", "order_id"), ("reviews", "orders", "order_id"),
        ("orders", "items", "order_id"), ("orders", "payments", "order_id"),
    ]:
        if child in tables and parent in tables:
            check(f"{child.title()} without matching {parent}", child,
                  f"{key} NOT IN (SELECT {key} FROM {parent})",
                  f"Unmatched {key} values. Check source coverage and cancellations.")
    return dict(tables=tables, kpis=kpis, charts=charts, checks=checks)
