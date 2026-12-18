"""Build a repeatable Olist snapshot using Python 3.11+ and SQLite."""
import argparse
import json
import os
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from olist.dashboard import render
from olist.load import COLUMNS, ingest
from olist.metrics import metrics

ROOT = Path(__file__).resolve().parent


def profile(db, tables):
    for table, count in tables.items():
        for col in COLUMNS[table]:
            filled, distinct = db.execute(
                f"SELECT count({col}), count(DISTINCT {col}) FROM {table}"
            ).fetchone()
            yield dict(table=table, column=col, rows=count,
                       missing=count - filled, distinct=distinct)


def build(incoming, output):
    if not incoming.is_dir() or incoming.resolve() == output.resolve():
        raise ValueError("Choose an existing input directory separate from output.")
    output.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        work = Path(tmp)
        with closing(sqlite3.connect(work / "warehouse.sqlite")) as db:
            db.execute("PRAGMA temp_store=MEMORY")
            files = ingest(db, incoming, output)
            for f in files:
                print(f"{f['status']:12} {f['file']}  {f['rows']:,}  {f['reason']}")
            if not any(f['status'] == 'loaded' for f in files):
                print("No valid files. Previous outputs unchanged.")
                return 2
            db.execute("CREATE TABLE audit(file,table_name,status,rows,reason,sha256)")
            db.executemany("INSERT INTO audit VALUES (:file,:table,:status,:rows,:reason,:sha256)", files)
            generated = datetime.now(timezone.utc).isoformat(timespec="seconds")
            data = metrics(db)
            report = dict(files=files, generated=generated, demo=False, metrics=data,
                          profiles=list(profile(db, data["tables"])))
            db.commit()
        (work / "report.json").write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")
        (work / "dashboard.html").write_text(render(report), encoding="utf-8")
        # Predictions and scores belong to the previous snapshot.
        (output / "model_metrics.json").unlink(missing_ok=True)
        for name in ("warehouse.sqlite", "report.json", "dashboard.html"):
            os.replace(work / name, output / name)
    print(f"Dashboard: {output / 'dashboard.html'}")
    return 2 if any(f['status'] == 'quarantined' for f in files) else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=ROOT / "data/incoming")
    parser.add_argument("--output", type=Path, default=ROOT / "output")
    parser.add_argument("--download", action="store_true", help="Fetch verified public Olist snapshot into a separate folder")
    args = parser.parse_args()
    if args.download:
        from olist.download import download
        args.input = download(ROOT / "data/kaggle")
    raise SystemExit(build(args.input, args.output))
