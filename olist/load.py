"""Load Olist snapshots into a fresh SQLite database, preserving the source bytes.

One snapshot per table. Files are processed in lexical order. A second distinct
version is quarantined rather than appended or used to replace a valid table.
"""
import csv
import hashlib
import os
import re
import shutil
import sqlite3
import tempfile
from datetime import datetime
from pathlib import Path

# All SQL identifiers come from these contracts, never from input headers.
# Retain Olist's original spellings (including "lenght") and leading zeroes.
_CONTRACTS = {
    # primary key, additional required columns, optional columns
    "customers": ("customer_id", "customer_unique_id",
                  "customer_zip_code_prefix customer_city customer_state"),
    "orders": ("order_id", "customer_id order_status order_purchase_timestamp",
               "order_approved_at order_delivered_carrier_date "
               "order_delivered_customer_date order_estimated_delivery_date"),
    "items": ("order_id order_item_id", "product_id seller_id price freight_value",
              "shipping_limit_date"),
    "payments": ("order_id payment_sequential", "payment_type payment_value",
                 "payment_installments"),
    "products": ("product_id", "",
                 "product_category_name product_name_lenght product_description_lenght "
                 "product_photos_qty product_weight_g product_length_cm product_height_cm "
                 "product_width_cm"),
    "sellers": ("seller_id", "", "seller_zip_code_prefix seller_city seller_state"),
    "reviews": ("review_id order_id", "review_score",
                "review_comment_title review_comment_message review_creation_date "
                "review_answer_timestamp"),
    # ZIP prefixes and even entire coordinate observations can repeat.
    "geolocation": ("", "geolocation_zip_code_prefix geolocation_lat geolocation_lng",
                    "geolocation_city geolocation_state"),
    "translations": ("product_category_name", "product_category_name_english", ""),
}
COLUMNS = {t: tuple(" ".join(parts).split()) for t, parts in _CONTRACTS.items()}
REQUIRED = {t: tuple(" ".join(parts[:2]).split()) for t, parts in _CONTRACTS.items()}
_DATES = {c for cols in COLUMNS.values() for c in cols
          if c.endswith(("_timestamp", "_date", "_at"))}
_MONEY = {"price", "freight_value", "payment_value"}
_COORD = {"geolocation_lat": 90, "geolocation_lng": 180}
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}(?: [0-9]{2}:[0-9]{2}:[0-9]{2})?")
_AMOUNT = re.compile(r"[0-9]{1,12}(?:[.][0-9]{1,2})?")


def _identify(header):
    if not all(header) or not header or len(header) != len(set(header)):
        raise ValueError("Missing or duplicate column names")
    matches = [t for t, cols in COLUMNS.items()
               if set(REQUIRED[t]) <= set(header) <= set(cols)]
    if len(matches) != 1:
        raise ValueError("Unknown CSV schema, missing required columns or extra columns")
    return matches[0]


def _check(field, value):
    if field in _MONEY and not _AMOUNT.fullmatch(value):
        raise ValueError("Expected nonnegative monetary amount with up to two decimals")
    if field in _DATES:
        if not _DATE.fullmatch(value):
            raise ValueError("Expected YYYY-MM-DD or YYYY-MM-DD HH:MM:SS")
        datetime.fromisoformat(value)
    if field in _COORD:
        if "_" in value or not abs(float(value)) <= _COORD[field]:
            raise ValueError("Coordinate outside range")
    if field == "review_score" and value not in ("1", "2", "3", "4", "5"):
        raise ValueError("Expected rating from 1 to 5")
    if field in ("order_item_id", "payment_sequential", "payment_installments"):
        if not re.fullmatch(r"[0-9]{1,12}", value):
            raise ValueError("Expected an integer")
        if int(value) == 0 and field != "payment_installments":
            raise ValueError("Expected a positive sequence number")
        return str(int(value))
    return value


def _rows(reader, header, table):
    required = set(REQUIRED[table])
    for row in reader:
        if not row:
            continue
        if len(row) != len(header) or any("\0" in s for s in row):
            raise ValueError(f"Line {reader.line_num}: malformed record")
        for i, field in enumerate(header):
            value = row[i].strip() or None
            if value is None and field in required:
                raise ValueError(f"Line {reader.line_num}: missing {field}")
            try:
                row[i] = _check(field, value) if value is not None else None
            except ValueError:
                raise ValueError(f"Line {reader.line_num}: invalid {field}") from None
        yield row


def _load(conn, stream, entry, accepted):
    reader = csv.reader(stream, strict=True)
    header = [s.strip().lower() for s in next(reader, [])]
    table = entry["table"] = _identify(header)
    if table in accepted:
        raise ValueError(f"Conflicting snapshot for {table}. Supply one version per table")
    columns = [f"{c} TEXT" for c in COLUMNS[table]]
    keys = _CONTRACTS[table][0].split()
    if keys:
        columns.append(f"PRIMARY KEY ({','.join(keys)})")
    conn.execute(f"CREATE TABLE {table} ({','.join(columns)})")
    marks = ",".join("?" for _ in header)
    result = conn.executemany(
        f"INSERT INTO {table} ({','.join(header)}) VALUES ({marks})",
        _rows(reader, header, table),
    )
    if result.rowcount < 1:
        raise ValueError("Header without data rows")
    return result.rowcount


def _store(path, storage, folder, digest):
    dest = storage / folder / digest
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / ("source.csv" if folder == "raw" else "source.bin")
    if target.is_file():
        with target.open("rb") as src:
            if hashlib.file_digest(src, "sha256").hexdigest() == digest:
                return
    os.replace(path, target)


def ingest(conn: sqlite3.Connection, incoming: Path, storage: Path) -> list[dict]:
    """Return the audit trail. A bad file rolls back its whole table.

    Pass a fresh database per run. Invalid input is isolated. Storage and
    database infrastructure errors propagate so callers can abort publication.
    """
    entries, accepted, seen = [], set(), {}
    storage.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=storage) as tmp:
        staged = Path(tmp) / "source"
        for path in sorted(incoming.iterdir(), key=lambda p: (p.name.casefold(), p.name)):
            if path.name.startswith(".") or path.is_symlink() or not path.is_file():
                continue
            entry = dict(file=path.name, table="", status="quarantined",
                         rows=0, reason="", sha256="")
            entries.append(entry)
            try:
                shutil.copyfile(path, staged)
            except OSError as exc:
                entry["reason"] = f"Could not stage file: {exc.strerror}"
                continue
            with staged.open("rb") as src:
                digest = entry["sha256"] = hashlib.file_digest(src, "sha256").hexdigest()
            if path.suffix.lower() != ".csv":
                entry["reason"] = "Unsupported extension. Expected CSV"
            elif digest in seen:
                entry.update(status="duplicate", table=seen[digest]["table"],
                             reason=f"Identical to {seen[digest]['file']}")
                continue
            else:
                conn.execute("SAVEPOINT ingest_csv")
                try:
                    with staged.open(encoding="utf-8-sig", newline="") as src:
                        count = _load(conn, src, entry, accepted)
                except (ValueError, csv.Error, sqlite3.IntegrityError) as exc:
                    conn.execute("ROLLBACK TO ingest_csv")
                    entry["reason"] = str(exc)
                else:
                    entry.update(status="loaded", rows=count)
                    accepted.add(entry["table"])
                    seen[digest] = entry
                finally:
                    conn.execute("RELEASE ingest_csv")
            folder = "raw" if entry["status"] == "loaded" else "quarantine"
            _store(staged, storage, folder, digest)
    return entries
