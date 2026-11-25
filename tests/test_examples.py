"""The committed examples/ must stay portable and open in Tableau: no local paths, valid datatypes,
every workbook field present in the CSV it ships with, and metrics that reconcile."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from xml.etree import ElementTree as ET

EX = Path(__file__).resolve().parent.parent / "examples" / "cash_close_review"
TYPES = {"string", "integer", "real", "date", "datetime", "boolean"}


def test_example_has_no_local_paths() -> None:
    for f in EX.rglob("*"):
        if f.is_file() and f.suffix in {".twb", ".md", ".json", ".html", ".yaml"}:
            assert "/Users/" not in f.read_text(encoding="utf-8"), f


def test_example_workbook_opens_portably() -> None:
    twb = next((EX / "output" / "tableau").glob("*.twb"))
    root = ET.parse(twb).getroot()
    conns = [c for c in root.iter("connection") if c.get("class") == "textscan"]
    assert conns and all(c.get("directory") == "." for c in conns)
    for c in conns:
        assert (twb.parent / str(c.get("filename"))).is_file()
    header = next(csv.reader((twb.parent / "cash_items.csv").open()))
    for col in (c for ds in root.iter("datasource") for c in ds.findall("column")):
        assert col.get("datatype") in TYPES, col.attrib
    for mr in root.iter("metadata-record"):
        if mr.get("class") == "column":
            assert mr.findtext("local-type") in TYPES
            assert mr.findtext("remote-name") in header


def test_example_metrics_reconcile() -> None:
    v = json.loads((EX / "output" / "verification.json").read_text())
    assert v["ok"] and not v["problems"]
    rows = list(csv.DictReader((EX / "input" / "cash_items.csv").open()))
    assert len(rows) == v["metrics"]["cash_items"]
    assert round(sum(float(r["amount_usd"]) for r in rows), 2) == v["metrics"]["cash_usd"]
