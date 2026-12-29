"""Build the refinery database from the EIA Refinery Capacity Report workbook plus this repository's Indian data, check it, and export CSV.

Usage:  python scripts/build_refdb.py /path/to/refcap26.xlsx [--out refinery_design/data/refdb] [--sqlite refineries.sqlite]
The workbook is downloaded from https://www.eia.gov/petroleum/refinerycapacity/ (public domain).  Needs openpyxl (a dev dependency).
Progress and time to completion are shown per stage; every consistency check is printed and any failure stops the build.
"""
import sys
import time
from pathlib import Path

import openpyxl

from refinery_design.planning.progress import Progress
from refinery_design.refdb import checks
from refinery_design.refdb.build import build, export_csv


def main(xlsx: str, out: Path, sqlite_path: str | None):
    t0 = time.perf_counter()
    stages = ["read workbook", "parse and load", "consistency checks", "export CSV"]
    pr = Progress("refdb", len(stages))
    wb = openpyxl.load_workbook(xlsx, read_only=True, data_only=True)
    rows = list(wb.worksheets[0].iter_rows(values_only=True))
    hdr = rows[0]
    recs = [dict(zip(hdr, r)) for r in rows[1:] if r[hdr.index("SITE")] is not None]
    pr.update(note=f"{len(recs)} rows")
    conn = build(recs, sqlite_path or ":memory:")
    n_ref, n_cap = (conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("refineries", "unit_capacity"))
    pr.update(note=f"{n_ref} refineries, {n_cap} capacity rows")
    cs = checks.run_all(conn)
    for c in cs:
        print("  " + c.line())
    pr.update(note=f"{sum(c.passed for c in cs)}/{len(cs)} passed")
    checks.assert_all(cs)
    files = export_csv(conn, out)
    pr.update(note=", ".join(p.name for p in files))
    print(f"done in {time.perf_counter() - t0:.1f}s")


if __name__ == "__main__":
    a = sys.argv[1:]
    out = Path(a[a.index("--out") + 1]) if "--out" in a else Path("refinery_design/data/refdb")
    main(a[0], out, a[a.index("--sqlite") + 1] if "--sqlite" in a else None)
