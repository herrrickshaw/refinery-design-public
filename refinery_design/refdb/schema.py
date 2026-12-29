"""SQLite schema for the refinery database (standard library only).

Provenance is part of every capacity row: ``source_id`` points at ``sources`` (title, publisher, URL, licence, grade A/B/C), ``basis`` says what the number
means (stream day, calendar day, annual), ``horizon`` separates current from projected capacity, ``as_of`` is the date the source states.
Grades follow the repo: A = the document's own text was read, B = a public document quoting it, C = web page / summary.
"""
from __future__ import annotations

import sqlite3

from .units import UNIT_TYPES

DDL = """
CREATE TABLE IF NOT EXISTS sources (
    source_id TEXT PRIMARY KEY, title TEXT NOT NULL, publisher TEXT, url TEXT, licence TEXT, grade TEXT NOT NULL CHECK (grade IN ('A','B','C')),
    retrieved TEXT, notes TEXT);
CREATE TABLE IF NOT EXISTS unit_types (
    unit_type TEXT PRIMARY KEY, label TEXT NOT NULL, category TEXT NOT NULL, default_unit TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS refineries (
    refinery_id TEXT PRIMARY KEY, name TEXT NOT NULL, operator TEXT, owner TEXT, country TEXT NOT NULL, admin_area TEXT, region TEXT, district TEXT,
    status TEXT, commissioned_year INTEGER, latitude REAL, longitude REAL, source_id TEXT NOT NULL REFERENCES sources(source_id), notes TEXT);
CREATE TABLE IF NOT EXISTS unit_capacity (
    refinery_id TEXT NOT NULL REFERENCES refineries(refinery_id), unit_type TEXT NOT NULL REFERENCES unit_types(unit_type),
    value REAL NOT NULL CHECK (value > 0), unit TEXT NOT NULL, basis TEXT NOT NULL CHECK (basis IN ('stream_day','calendar_day','annual','unspecified')),
    horizon TEXT NOT NULL CHECK (horizon IN ('current','next_year','planned')), as_of TEXT NOT NULL, source_id TEXT NOT NULL REFERENCES sources(source_id),
    status TEXT, note TEXT,
    PRIMARY KEY (refinery_id, unit_type, basis, horizon, as_of, source_id, note));
CREATE VIEW IF NOT EXISTS v_current_stream_day AS
    SELECT refinery_id, unit_type, value, unit, as_of, source_id FROM unit_capacity WHERE horizon = 'current' AND basis = 'stream_day';
"""


def connect(path: str = ":memory:") -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(DDL)
    conn.executemany("INSERT OR IGNORE INTO unit_types VALUES (?,?,?,?)", [(k, *v) for k, v in UNIT_TYPES.items()])
    conn.commit()
    return conn


def add_source(conn: sqlite3.Connection, source_id: str, title: str, grade: str, publisher: str = "", url: str = "", licence: str = "",
               retrieved: str = "", notes: str = "") -> None:
    conn.execute("INSERT OR REPLACE INTO sources VALUES (?,?,?,?,?,?,?,?)", (source_id, title, publisher, url, licence, grade, retrieved, notes))
