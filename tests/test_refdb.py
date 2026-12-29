"""Refinery database: parser, schema, loaders, queries and consistency checks.  Fixtures are synthetic test data, not real refineries."""
import sqlite3
from pathlib import Path

import pytest

from refinery_design.complexity import nelson_complexity
from refinery_design.properties import BBL_M3
from refinery_design.refdb import checks, eia, india
from refinery_design.refdb.build import build, export_csv, insert, load_csv
from refinery_design.refdb.query import bbl_per_d_from_t_per_yr, country_totals, nelson_from_units, preferred_capacity, us_summary
from refinery_design.refdb.schema import add_source, connect
from refinery_design.refdb.units import UNIT_TYPES, eia_supply, slug

DATA = Path(__file__).parent.parent / "refinery_design" / "data" / "refdb"
CAL, STR = "Atmospheric Crude Distillation Capacity (barrels per {} day)", "Atmospheric Crude Distillation Capacity (barrels per stream day)"
DS = "Downstream Charge Capacity, Current Year (barrels per {} day)"


def row(site, product, supply, q, company="TEST CORP A", state="Texas", padd="3", district="Texas Gulf Coast"):
    return {"CORPORATION": company, "SURVEY": "820", "PERIOD": "26", "COMPANY_NAME": company, "RDIST_LABEL": district, "STATE_NAME": state, "SITE": site, "PADD": padd,
            "PRODUCT": product, "SUPPLY": supply, "QUANTITY": q}


def fixture_rows():
    r = []
    # refinery ALPHA: operating, FCC + coker + lubes
    for prod, cal, st in (("TOTAL OPERABLE CAPACITY", 190000, 200000), ("OPERATING CAPACITY", 190000, 200000)):
        r += [row("ALPHA", prod, CAL.format("calendar"), cal), row("ALPHA", prod, STR, st)]
    r += [row("ALPHA", "CAT CRACKING: FRESH FEED", DS.format("stream"), 80000), row("ALPHA", "CAT CRACKING: FRESH FEED", DS.format("calendar"), 76000),
          row("ALPHA", "THERM CRACKING, DELAYED COKING", DS.format("stream"), 40000), row("ALPHA", "VACUUM DISTILLATION", DS.format("stream"), 90000),
          row("ALPHA", "DESULFURIZATION, DIESEL FUEL", DS.format("stream"), 70000), row("ALPHA", "CAT REFORMING: LOW PRESSURE", DS.format("stream"), 30000),
          row("ALPHA", "HYDROGEN (MMCFD)", "Production Capacity, Current Year (barrels per steam day except sulfur and hydrogen)", 60),
          row("ALPHA", "ALKYLATES", "Production Capacity, Next Year (barrels per stream day except sulfur and hydrogen)", 22000),
          row("ALPHA", "TOTAL OPER CAP (PROJECTED, NEXT YEAR)", STR, 205000)]
    # refinery BRAVO: idle
    for prod in ("TOTAL OPERABLE CAPACITY", "IDLE CAPACITY"):
        r += [row("BRAVO", prod, CAL.format("calendar"), 9500, state="Nevada", padd="5", district="West Coast"), row("BRAVO", prod, STR, 10000, state="Nevada", padd="5", district="West Coast")]
    # CHARLIE: a gas plant with no crude unit
    r += [row("CHARLIE", "ISOMERIZATION (ISOBUTANE)", "Production Capacity, Current Year (barrels per steam day except sulfur and hydrogen)", 5000, company="TEST CORP B")]
    return r


@pytest.fixture
def conn():
    return build(fixture_rows())


# ---------------------------------------------------------------- units and parser
def test_supply_label_gives_basis_and_horizon():
    assert eia_supply("Downstream Charge Capacity, Next Year (barrels per stream day)") == ("stream_day", "next_year")
    assert eia_supply("Atmospheric Crude Distillation Capacity (barrels per calendar day)") == ("calendar_day", "current")
    assert eia_supply("Production Capacity, Current Year (barrels per steam day except sulfur and hydrogen)") == ("stream_day", "current")
    assert slug("TOTAL Oil & Gas, LLC") == "total-oil-gas-llc"


def test_parser_maps_units_bases_and_statuses():
    refs, caps = eia.parse(fixture_rows())
    st = {r["name"]: r["status"] for r in refs}
    assert st == {"Alpha": "operating", "Bravo": "idle", "Charlie": "no crude unit"}
    by = {(c["refinery_id"].split("/")[2], c["unit_type"], c["basis"], c["horizon"]): c for c in caps}
    assert by[("alpha", "CDU", "calendar_day", "current")]["value"] == 190000 and by[("alpha", "CDU", "stream_day", "current")]["value"] == 200000
    assert by[("alpha", "CDU", "stream_day", "next_year")]["value"] == 205000
    assert by[("alpha", "HYDROGEN", "stream_day", "current")]["unit"] == "MMcf/d" and by[("alpha", "FCC", "calendar_day", "current")]["value"] == 76000
    assert by[("alpha", "ALKYLATION", "stream_day", "next_year")]["value"] == 22000
    assert all(c["unit"] == UNIT_TYPES[c["unit_type"]][2] for c in caps)


def test_partly_idle_status():
    rows = fixture_rows() + [row("ALPHA", "IDLE CAPACITY", STR, 5000), row("ALPHA", "IDLE CAPACITY", CAL.format("calendar"), 4750)]
    refs, _ = eia.parse(rows)
    assert {r["name"]: r["status"] for r in refs}["Alpha"] == "partly idle"


def test_unmapped_missing_and_nonpositive_inputs_are_refused_not_dropped():
    with pytest.raises(ValueError, match="unmapped"):
        eia.parse([row("ALPHA", "SOMETHING NEW", STR, 1)])
    with pytest.raises(ValueError, match="missing columns"):
        eia.parse([{"SITE": "X"}])
    with pytest.raises(ValueError, match="non-positive"):
        eia.parse([row("ALPHA", "VACUUM DISTILLATION", DS.format("stream"), 0)])
    with pytest.raises(ValueError, match="non-positive"):
        eia.parse([row("ALPHA", "VACUUM DISTILLATION", DS.format("stream"), None)])


# ---------------------------------------------------------------- schema
def test_schema_enforces_keys_positive_values_and_bases(conn):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO unit_capacity VALUES ('nope','CDU',1,'bbl/d','stream_day','current','2026-01-01','EIA-820-2026',NULL,'')")
    rid = conn.execute("SELECT refinery_id FROM refineries LIMIT 1").fetchone()[0]
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO unit_capacity VALUES (?,'CDU',-5,'bbl/d','stream_day','current','2026-01-01','EIA-820-2026',NULL,'x')", (rid,))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO unit_capacity VALUES (?,'CDU',5,'bbl/d','per_fortnight','current','2026-01-01','EIA-820-2026',NULL,'x')", (rid,))
    with pytest.raises(sqlite3.IntegrityError):
        add_source(conn, "bad", "t", "Z")


# ---------------------------------------------------------------- India and manual nameplates
def test_india_loader_units_and_provenance(conn):
    refs, caps = india.load()
    assert len(refs) == 24 and {r["country"] for r in refs} == {"IN"}
    p = [c for c in caps if c["refinery_id"] == "IN/iocl-paradip"]
    osep = {c["unit_type"]: c["value"] for c in p if c["source_id"] == india.SRC_OSEP}
    assert osep["CDU_T"] == 15e6 and osep["THERMAL_COKER_T"] == 4.4e6 and osep["FCC_INDIA"] == 4.17e6
    assert all(c["unit"] == "t/yr" and c["basis"] == "annual" for c in caps)
    assert any(c["horizon"] == "planned" for c in caps) and any(c["horizon"] == "current" and c["unit_type"] == "FCC_INDIA" for c in caps)


def test_preferred_capacity_takes_the_highest_grade_and_never_overwrites():
    conn = build(fixture_rows())
    conn.close()
    real = load_csv(DATA)
    v = preferred_capacity(real, "IN/iocl-paradip", "FCC_INDIA", "annual")
    assert v[2] == india.SRC_OSEP and v[0] == 4.17e6                       # grade A beats grade B
    n = real.execute("SELECT COUNT(*) FROM unit_capacity WHERE refinery_id='IN/iocl-paradip' AND unit_type='FCC_INDIA' AND basis='annual' AND horizon='current'").fetchone()[0]
    assert n == 3                                                          # PPAC-compiled, OSEP and OGJ values all kept
    assert preferred_capacity(real, "IN/iocl-paradip", "LUBES", "annual") is None


def test_barrels_per_day_from_tonnes_per_year():
    assert bbl_per_d_from_t_per_yr(15e6) == pytest.approx(15e6 * 1000.0 / 870.0 / BBL_M3 / 365.0, rel=1e-12)
    assert bbl_per_d_from_t_per_yr(15e6, 800.0) > bbl_per_d_from_t_per_yr(15e6, 900.0)


# ---------------------------------------------------------------- queries
def test_us_summary_nci_matches_the_repo_function(conn):
    s = {r["name"]: r for r in us_summary(conn, "EIA-820-2026")}
    a = s["Alpha"]
    assert a["cdu"] == 200000 and a["fcc"] == 80000 and a["coker"] == 40000 and a["hds"] == 70000 and a["conversion_ratio"] == pytest.approx(0.6)
    expect = nelson_complexity(200000, {"vacuum": 90000, "thermal": 40000, "hydrorefining": 70000, "reforming": 30000, "fcc": 80000, "alkylation": 0.0})
    assert a["nci"] == pytest.approx(expect, rel=1e-12)
    assert s["Bravo"]["cdu"] == 10000 and s["Bravo"]["nci"] == pytest.approx(1.0)
    assert s["Charlie"]["cdu"] is None and s["Charlie"]["nci"] is None and s["Charlie"]["conversion_ratio"] is None
    assert nelson_from_units({}) is None


def test_country_totals(conn):
    assert country_totals(conn, "CDU", "stream_day") == {"US": 210000.0}


# ---------------------------------------------------------------- checks on the fixture and on the real data
def test_integrity_checks_pass_on_the_fixture_and_catch_an_orphan(conn):
    assert_ok = checks.check_integrity(conn)
    assert all(c.passed for c in assert_ok)
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute("INSERT INTO unit_capacity VALUES ('ghost','CDU',1,'bbl/d','stream_day','current','2026-01-01','EIA-820-2026',NULL,'x')")
    bad = checks.check_integrity(conn)
    assert any(not c.passed for c in bad if "orphan" in c.name)


def test_reconciliation_fails_on_the_fixture_because_it_is_not_the_real_report(conn):
    assert any(not c.passed for c in checks.check_eia_reconciliation(conn))


def test_cdu_identity_catches_operating_plus_idle_mismatch(conn):
    assert all(c.passed for c in checks.check_cdu_identities(conn))
    conn.execute("UPDATE unit_capacity SET value = value + 1000 WHERE unit_type='CDU_OPERATING' AND basis='stream_day'")
    assert any(not c.passed for c in checks.check_cdu_identities(conn) if "operating + idle" in c.name)


def test_unit_sanity_catches_a_conversion_unit_larger_than_the_crude_unit(conn):
    conn.execute("UPDATE unit_capacity SET value = 900000 WHERE unit_type='FCC' AND basis='stream_day'")
    assert any(not c.passed for c in checks.check_unit_sanity(conn, max_exceptions_share=0.0) if c.name.startswith("FCC"))


def test_multi_source_check_lists_small_gaps_and_fails_gross_ones():
    real = load_csv(DATA)
    ok = checks.check_multi_source(real)[0]
    assert ok.passed and "THERMAL_COKER_T" in ok.detail and "7.3" in ok.detail
    real.execute("UPDATE unit_capacity SET value = value * 3 WHERE refinery_id='IN/iocl-paradip' AND unit_type='THERMAL_COKER_T' AND source_id=?", (india.SRC_OGJ,))
    assert not checks.check_multi_source(real)[0].passed


def test_committed_real_data_passes_every_check_and_matches_known_totals():
    real = load_csv(DATA)
    assert all(c.passed for c in checks.run_all(real))
    pub = checks.published_totals()
    assert real.execute("SELECT COUNT(*) FROM refineries WHERE country='US'").fetchone()[0] == pub["us"]["refineries"] == 130
    assert real.execute("SELECT COUNT(*) FROM refineries WHERE country='IN'").fetchone()[0] == 24
    stream = country_totals(real, "CDU", "stream_day")["US"]
    assert stream == pub["us"]["cdu_stream_day"][0]
    assert real.execute("SELECT COUNT(*) FROM unit_capacity WHERE source_id='EIA-820-2026'").fetchone()[0] == 3336
    assert {r[0] for r in real.execute("SELECT DISTINCT region FROM refineries WHERE country='US'")} == {f"PADD {i}" for i in range(1, 6)}


def test_reconciliation_catches_a_corrupted_real_total():
    real = load_csv(DATA)
    real.execute("UPDATE unit_capacity SET value = value + 100 WHERE rowid = (SELECT rowid FROM unit_capacity WHERE unit_type='CDU' AND basis='calendar_day' AND horizon='current' "
                 "AND source_id='EIA-820-2026' LIMIT 1)")
    assert any(not c.passed for c in checks.check_eia_reconciliation(real))


def test_nci_rule_catches_a_high_index_without_lubes(conn):
    conn.execute("UPDATE unit_capacity SET value = value * 100 WHERE unit_type='FCC' AND basis='stream_day'")
    res = checks.check_unit_sanity(conn, max_exceptions_share=1.0)
    rule = [c for c in res if "index above 30" in c.name][0]
    assert not rule.passed and "Alpha" in rule.detail


# ---------------------------------------------------------------- export round trip
def test_csv_export_round_trips(tmp_path):
    src = load_csv(DATA)
    files = export_csv(src, tmp_path)
    assert {p.name for p in files} == {"sources.csv", "unit_types.csv", "refineries.csv", "unit_capacity.csv"}
    back = load_csv(tmp_path)
    for t in ("sources", "refineries", "unit_capacity"):
        assert back.execute(f"SELECT COUNT(*) FROM {t}").fetchone() == src.execute(f"SELECT COUNT(*) FROM {t}").fetchone()
    assert [tuple(r) for r in back.execute("SELECT * FROM unit_capacity ORDER BY 1,2,3,4,5,6,7,8")] == [tuple(r) for r in src.execute("SELECT * FROM unit_capacity ORDER BY 1,2,3,4,5,6,7,8")]


def test_connect_is_idempotent_and_insert_helper_works():
    c = connect()
    c = connect(":memory:")
    add_source(c, "S", "t", "A")
    insert(c, [{"refinery_id": "X/1", "name": "n", "operator": None, "owner": None, "country": "XX", "admin_area": None, "region": None, "district": None, "status": "operating",
                "commissioned_year": None, "latitude": None, "longitude": None, "source_id": "S", "notes": ""}],
           [{"refinery_id": "X/1", "unit_type": "CDU", "value": 5.0, "unit": "bbl/d", "basis": "stream_day", "horizon": "current", "as_of": "2026-01-01", "source_id": "S", "status": None, "note": ""}])
    assert c.execute("SELECT value FROM v_current_stream_day").fetchone()[0] == 5.0
