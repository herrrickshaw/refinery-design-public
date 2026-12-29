"""Build the refinery database from its sources and export CSV.  Used by ``scripts/build_refdb.py``."""
from __future__ import annotations

import csv
import sqlite3
from pathlib import Path

from . import eia, india
from .schema import add_source, connect

EIA_SOURCE = dict(source_id=eia.SOURCE_ID, title="EIA Refinery Capacity Report 2026: Refinery Capacity Data by individual refinery as of January 1, 2026 (Form EIA-820)",
                  grade="A", publisher="U.S. Energy Information Administration", url="https://www.eia.gov/petroleum/refinerycapacity/refcap26.xlsx",
                  licence="U.S. government publication, public domain (cite EIA)", retrieved="2026-11-29",
                  notes="Stream-day crude capacity is calendar-day / 0.95 where EIA imputes (820notes.pdf); 130 operable refineries; totals reconcile to Table 1 of refcap26.pdf.")


def insert(conn: sqlite3.Connection, refs: list[dict], caps: list[dict]) -> None:
    conn.executemany("INSERT OR IGNORE INTO refineries VALUES (:refinery_id,:name,:operator,:owner,:country,:admin_area,:region,:district,:status,:commissioned_year,:latitude,:longitude,:source_id,:notes)", refs)
    conn.executemany("INSERT INTO unit_capacity VALUES (:refinery_id,:unit_type,:value,:unit,:basis,:horizon,:as_of,:source_id,:status,:note)", caps)


def build(eia_rows, path: str = ":memory:", india_path: Path | None = None) -> sqlite3.Connection:
    conn = connect(path)
    for s in [EIA_SOURCE, *india.SOURCES]:
        add_source(conn, **s)
    insert(conn, *eia.parse(eia_rows))
    insert(conn, *india.load(india_path))
    conn.commit()
    return conn


def export_csv(conn: sqlite3.Connection, outdir: Path) -> list[Path]:
    outdir.mkdir(parents=True, exist_ok=True)
    written = []
    for table, order in (("sources", "source_id"), ("unit_types", "unit_type"), ("refineries", "refinery_id"),
                         ("unit_capacity", "refinery_id, unit_type, basis, horizon, as_of, source_id, note")):
        cur = conn.execute(f"SELECT * FROM {table} ORDER BY {order}")
        p = outdir / f"{table}.csv"
        with open(p, "w", newline="") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow([d[0] for d in cur.description])
            w.writerows(cur)
        written.append(p)
    return written


def load_csv(indir: Path, path: str = ":memory:") -> sqlite3.Connection:
    """Rebuild the database from the committed CSV export (no openpyxl needed)."""
    conn = connect(path)
    for table in ("sources", "refineries", "unit_capacity"):
        with open(indir / f"{table}.csv", newline="") as f:
            rows = list(csv.DictReader(f))
        cols = list(rows[0])
        conv = lambda v: None if v == "" else v
        conn.executemany(f"INSERT OR REPLACE INTO {table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", [[conv(r[c]) for c in cols] for r in rows])
    conn.commit()
    return conn
