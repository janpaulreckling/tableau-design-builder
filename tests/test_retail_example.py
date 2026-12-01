"""Online Retail II preparation (scripts/make_retail_example.py): every line is classified once, credits stay in as
negative rows without an order id, non-sales are excluded and counted, and rows without a customer id are kept."""

from __future__ import annotations

import csv
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("make_retail_example", ROOT / "scripts" / "make_retail_example.py")
assert spec and spec.loader
M = importlib.util.module_from_spec(spec)
sys.modules["make_retail_example"] = M
spec.loader.exec_module(M)

HEAD = ["sheet", "invoice", "stock_code", "description", "quantity", "invoice_date", "price", "customer_id", "country"]


def _line(invoice: str, code: str, qty: str, day: str, price: str, cust: str = "1", sheet: str = "sheet2",
          desc: str = "MUG") -> list[str]:
    return [sheet, invoice, code, desc, qty, f"{day} 10:00", price, cust, "United Kingdom"]


def _prepare(tmp_path: Path, rows: list[list[str]]) -> tuple[dict[str, object], list[dict[str, str]]]:
    flat = tmp_path / "flat.csv"
    with flat.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(HEAD)
        w.writerows(rows)
    rec = M.prepare(flat, tmp_path / "prepared" / "sales.csv")
    out = list(csv.DictReader((tmp_path / "prepared" / "sales.csv").open(newline="", encoding="utf-8")))
    return rec, out


def test_classification_reconciles_every_line_and_keeps_credits_as_negative_rows(tmp_path: Path) -> None:
    rows = [
        _line("500001", "85048", "10", "2011-01-05", "2.50"),                 # sale 25.00
        _line("500001", "22423", "2", "2011-01-05", "10.00", cust=""),        # sale 20.00, no customer id: kept
        _line("C500009", "85048", "-4", "2011-01-20", "2.50"),                # credit -10.00
        _line("500002", "POST", "1", "2011-01-06", "18.00"),                  # postage: not a product
        _line("500003", "85048", "5", "2011-01-07", "0"),                     # price 0: excluded
        _line("A500010", "B", "1", "2011-01-08", "-100"),                     # bad-debt adjustment
        _line("500004", "85048", "7", "2011-12-20", "1.00"),                  # outside the window
        _line("500005", "85048", "3", "2010-12-05", "1.00", sheet="sheet1"),  # sheet1 is only compared
    ]
    rec, out = _prepare(tmp_path, rows)
    assert rec["window_lines_sheet2"] == 6 and rec["sales_lines"] == 2 and rec["credit_lines"] == 1
    assert rec["gross_sales_gbp"] == 45.0 and rec["credits_gbp"] == -10.0 and rec["net_sales_gbp"] == 35.0
    excluded = rec["excluded"]
    assert isinstance(excluded, dict) and set(excluded) == {"non_product_stock_code", "price_zero_or_negative"}
    assert rec["orders_with_sales"] == 1  # one invoice; the credit note is not an order
    credit = next(r for r in out if float(r["revenue_gbp"]) < 0)
    assert credit["order_id"] == "" and credit["units"] == "-4"
    assert sum(float(r["revenue_gbp"]) for r in out) == 35.0
    assert rec["kept_without_customer_id"] == {"lines": 1, "value_gbp": 20.0}


def test_exact_duplicates_are_kept_but_counted_and_sheet_overlap_is_compared(tmp_path: Path) -> None:
    dup = _line("500001", "85048", "1", "2011-02-01", "4.00")
    rows = [dup, dup, _line("500100", "85048", "2", "2010-12-03", "3.00"),
            _line("500100", "85048", "2", "2010-12-03", "3.00", sheet="sheet1")]
    rec, out = _prepare(tmp_path, rows)
    assert rec["exact_duplicate_lines_kept"] == {"lines": 1, "value_gbp": 4.0}
    assert len(out) == 3  # nothing is added twice from the overlapping sheet
    overlap = rec["sheet_overlap_2010_12_01_to_09"]
    assert isinstance(overlap, dict) and overlap["identical_distinct_rows"] is True


def test_product_name_is_the_most_frequent_description_of_the_stock_code(tmp_path: Path) -> None:
    rows = [_line("1", "85048", "1", "2011-03-01", "1", desc="GLASS BALL"),
            _line("2", "85048", "1", "2011-03-02", "1", desc="GLASS BALL"),
            _line("3", "85048", "1", "2011-03-03", "1", desc="glass ball lights")]
    _, out = _prepare(tmp_path, rows)
    assert {r["product"] for r in out} == {"GLASS BALL"}
