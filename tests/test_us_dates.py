"""US-formatted dates (3/31/2026) give the same months, KPIs and CSV copy as ISO dates (2026-03-31)."""

from __future__ import annotations

import csv
from pathlib import Path

import yaml

from tdb import data as D
from tdb import paths
from tdb.app.api import _iso_ts, _write_renamed

ROOT = paths.ROOT
SALES_YAML = ROOT / "datasets" / "sales_orders.yaml"
SALES_DIR = ROOT / "examples" / "sales_growth" / "input"


def _us(iso: str) -> str:
    y, m, d = iso[:10].split("-")
    return f"{int(m)}/{int(d)}/{y}" + iso[10:]


def _contract_on(tmp: Path, src_dir: Path) -> Path:
    cfg = yaml.safe_load(SALES_YAML.read_text(encoding="utf-8"))
    cfg["primary_source"] = cfg["fallback_source"] = str(src_dir)
    out = tmp / "datasets" / "sales_orders.yaml"
    out.parent.mkdir(parents=True)
    out.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return out


def test_us_dates_give_the_same_months_and_kpis_as_iso(tmp_path: Path) -> None:
    cfg = D.load_config(SALES_YAML)
    date_col = cfg["roles"]["date"]
    us_dir = tmp_path / "us"
    us_dir.mkdir()
    for name in cfg["tables"].values():
        if not name:
            continue
        with (SALES_DIR / name).open(newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        with (us_dir / name).open("w", newline="", encoding="utf-8") as g:
            w = csv.DictWriter(g, fieldnames=list(rows[0]))
            w.writeheader()
            for r in rows:
                if r.get(date_col):
                    r[date_col] = _us(r[date_col])
                w.writerow(r)
    iso = D.load(_contract_on(tmp_path / "a", SALES_DIR))
    us = D.load(_contract_on(tmp_path / "b", us_dir))
    assert D._months(us) == D._months(iso) and len(D._months(iso)) >= 13
    assert {k: m.value for k, m in us.metrics.items()} == {k: m.value for k, m in iso.metrics.items()}


def test_app_copy_writes_ticket_timestamps_as_iso(tmp_path: Path) -> None:
    src = tmp_path / "tickets.csv"
    src.write_text("Case ID,Opened,Closed\nT-1,3/31/2026 14:05,4/1/2026 09:30:15\nT-2,2026-04-02 08:00,\n",
                   encoding="utf-8")
    dest = tmp_path / "out.csv"
    _write_renamed(src, dest, {"ticket_id": "Case ID", "created_at": "Opened", "resolved_at": "Closed"},
                   ["ticket_id", "created_at", "resolved_at"])
    rows = list(csv.DictReader(dest.open(encoding="utf-8")))
    assert [(r["created_at"], r["resolved_at"]) for r in rows] == [
        ("2026-03-31 14:05", "2026-04-01 09:30:15"), ("2026-04-02 08:00", "")]
    assert _iso_ts("3/31/2026") == "2026-03-31 00:00" and _iso_ts("") is None and _iso_ts("soon") is None
