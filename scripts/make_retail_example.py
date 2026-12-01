"""Prepare the real-data sales_growth example from UCI Online Retail II and build its workbook.

    .venv/bin/python scripts/make_retail_example.py <path/to/online_retail_II.xlsx>

Source: UCI Machine Learning Repository #502, "Online Retail II" (Chen, D.), https://archive.ics.uci.edu/dataset/502,
licence CC BY 4.0 (attribution required). The raw file is NOT committed. Everything this script writes goes to the
ignored `work/retail/` folder: the flat extract of the xlsx, the prepared sales file, the reconciliation and the job
output. Re-running it rebuilds all of it from the xlsx (nothing is overwritten in the source file's folder).

Rules (deterministic; every excluded row is counted and valued in the reconciliation):
- Window: 2010-12-01 to 2011-11-30, twelve full calendar months. The log starts 2009-12-01 and ends 2011-12-09, so the
  last month of the source is partial and is left out; 2010-12 is the first month of the second sheet.
- The two sheets overlap (2010-12-01 to 2010-12-09). Rows are taken from the sheet that covers the whole month; the
  overlap in the other sheet is only compared (identical or not), never added twice.
- A SALE line has an invoice without a letter prefix, Quantity > 0, Price > 0 and a product stock code (five digits,
  optional letters). Revenue = Quantity x Price, in the source's currency (sterling, GBP).
- A CREDIT line is a cancellation (invoice prefix 'C', Quantity < 0, Price > 0, product stock code). It enters the
  file as a NEGATIVE revenue row with a blank order id, so net sales = gross sales - credits and the orders KPI
  still counts only invoices with sales.
- Excluded, each reason counted: non-product stock codes (POST, D, M, BANK CHARGES, AMAZONFEE, ADJUST, S, B, DOT,
  CRUK, gift vouchers and so on), invoices prefixed 'A' (bad-debt adjustments), price <= 0, negative quantity without a
  credit invoice, a 'C' invoice with positive quantity, rows with an unreadable date, quantity or price.
- Missing Customer ID rows are KEPT: no metric of this dashboard needs the customer. The count is reported.
- Exact duplicate lines within one sheet are KEPT (a repeated scan is not provably an error); count and value reported.
- Product name = the most frequent description of the stock code (the source has several spellings per code).
- No cost, category or margin exists in the source: those columns are not written, and the workbook says so.
"""

from __future__ import annotations

import csv
import json
import re
import sys
import zipfile
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "work" / "retail"
FIRST, LAST = "2010-12-01", "2011-11-30"
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
PRODUCT = re.compile(r"^\d{5}[A-Za-z]{0,3}$")
EPOCH = datetime(1899, 12, 30)
FLAT = ["sheet", "invoice", "stock_code", "description", "quantity", "invoice_date", "price", "customer_id", "country"]
OUT_COLUMNS = ["order_id", "order_date", "product", "revenue_gbp", "units", "region"]


def _shared_strings(z: zipfile.ZipFile) -> list[str]:
    out: list[str] = []
    with z.open("xl/sharedStrings.xml") as fh:
        for _, el in ET.iterparse(fh):
            if el.tag == NS + "si":
                out.append("".join(t.text or "" for t in el.iter(NS + "t")))
                el.clear()
    return out


def _col(ref: str) -> str:
    return re.match(r"[A-Z]+", ref).group(0)  # type: ignore[union-attr]


def flatten(xlsx: Path, dest: Path) -> None:
    """xlsx -> one flat CSV (both sheets, source values as text); the dates become ISO minutes."""
    with zipfile.ZipFile(xlsx) as z, dest.open("w", newline="", encoding="utf-8") as out:
        strings = _shared_strings(z)
        w = csv.writer(out)
        w.writerow(FLAT)
        for sheet in ("sheet1", "sheet2"):
            with z.open(f"xl/worksheets/{sheet}.xml") as fh:
                for _, row in ET.iterparse(fh):
                    if row.tag != NS + "row":
                        continue
                    cells: dict[str, str] = {}
                    for c in row.findall(NS + "c"):
                        v = c.find(NS + "v")
                        if v is None or v.text is None:
                            continue
                        cells[_col(c.get("r", ""))] = strings[int(v.text)] if c.get("t") == "s" else v.text
                    row.clear()
                    if cells.get("A") == "Invoice":  # header row
                        continue
                    try:  # an Excel serial day with float noise: round to the nearest minute
                        stamp = (EPOCH + timedelta(minutes=round(float(cells["E"]) * 1440))).strftime("%Y-%m-%d %H:%M")
                    except (ValueError, KeyError):
                        stamp = ""
                    cid = cells.get("G", "")
                    if cid.endswith(".0"):
                        cid = cid[:-2]
                    w.writerow([sheet, cells.get("A", ""), cells.get("B", ""), cells.get("C", ""), cells.get("D", ""),
                                stamp, cells.get("F", ""), cid, cells.get("H", "")])


def _classify(r: dict[str, str]) -> tuple[str, float, float]:
    """(class, quantity, revenue) of one raw line; class is 'sale', 'credit' or an exclusion reason."""
    try:
        qty, price = float(r["quantity"]), float(r["price"])
    except ValueError:
        return "unreadable_quantity_or_price", 0.0, 0.0
    if not r["invoice_date"]:
        return "unreadable_date", qty, qty * price
    value = qty * price
    inv, code = r["invoice"], r["stock_code"]
    if not PRODUCT.match(code):
        return "non_product_stock_code", qty, value
    if inv[:1] == "A":
        return "bad_debt_adjustment_invoice", qty, value
    if price <= 0:
        return "price_zero_or_negative", qty, value
    if inv[:1] == "C":
        return ("credit", qty, value) if qty < 0 else ("credit_invoice_positive_quantity", qty, value)
    if qty <= 0:
        return "negative_quantity_without_credit_invoice", qty, value
    return "sale", qty, value


def prepare(flat: Path, dest: Path) -> dict[str, object]:
    """Flat extract -> prepared sales file + reconciliation figures (also written as reconciliation.json)."""
    names: dict[str, Counter[str]] = defaultdict(Counter)
    window: list[dict[str, str]] = []
    overlap: dict[str, set[tuple[str, ...]]] = {"sheet1": set(), "sheet2": set()}
    sheet_rows = Counter()
    with flat.open(newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            sheet_rows[r["sheet"]] += 1
            day = r["invoice_date"][:10]
            key = (r["invoice"], r["stock_code"], r["quantity"], r["invoice_date"], r["price"], r["customer_id"])
            if "2010-12-01" <= day <= "2010-12-09":
                overlap[r["sheet"]].add(key)
            if r["description"].strip() and PRODUCT.match(r["stock_code"]):
                names[r["stock_code"]][r["description"].strip()] += 1
            # a month is taken from the sheet that covers all of it: December 2010 from sheet2, the rest from sheet2
            if r["sheet"] == "sheet2" and FIRST <= day <= LAST:
                window.append(r)
    product_name = {c: n.most_common(1)[0][0] for c, n in names.items()}

    classes: dict[str, dict[str, float]] = defaultdict(lambda: {"lines": 0, "value": 0.0})
    seen: Counter[tuple[str, ...]] = Counter()
    dup_lines, dup_value, no_customer_lines, no_customer_value = 0, 0.0, 0, 0.0
    kept: list[list[object]] = []
    for r in window:
        cls, qty, value = _classify(r)
        classes[cls]["lines"] += 1
        classes[cls]["value"] += value
        if cls in ("sale", "credit"):
            key = tuple(r[k] for k in ("invoice", "stock_code", "quantity", "invoice_date", "price", "customer_id"))
            seen[key] += 1
            if seen[key] > 1:
                dup_lines, dup_value = dup_lines + 1, dup_value + value
            if not r["customer_id"]:
                no_customer_lines, no_customer_value = no_customer_lines + 1, no_customer_value + value
            kept.append(["" if cls == "credit" else r["invoice"], r["invoice_date"],
                         product_name.get(r["stock_code"], r["stock_code"]), f"{value:.2f}", f"{qty:g}", r["country"]])
    kept.sort(key=lambda t: (str(t[1]), str(t[0]), str(t[2])))
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("w", newline="", encoding="utf-8") as out:
        w = csv.writer(out)
        w.writerow(OUT_COLUMNS)
        w.writerows(kept)

    gross = classes["sale"]["value"]
    credits = classes["credit"]["value"]
    month_net: dict[str, float] = defaultdict(float)
    for t in kept:
        month_net[str(t[1])[:7]] += float(str(t[3]))
    invoices = {str(t[0]) for t in kept if t[0]}
    excluded = {k: {"lines": int(v["lines"]), "value_gbp": round(v["value"], 2)}
                for k, v in sorted(classes.items()) if k not in ("sale", "credit")}
    rec: dict[str, object] = {
        "source_rows_by_sheet": dict(sheet_rows),
        "window": [FIRST, LAST],
        "window_lines_sheet2": len(window),
        "sales_lines": int(classes["sale"]["lines"]), "gross_sales_gbp": round(gross, 2),
        "credit_lines": int(classes["credit"]["lines"]), "credits_gbp": round(credits, 2),
        "net_sales_gbp": round(gross + credits, 2),
        "excluded": excluded,
        "file_rows": len(kept), "orders_with_sales": len(invoices),
        "net_sales_by_month_gbp": {m: round(v, 2) for m, v in sorted(month_net.items())},
        "kept_without_customer_id": {"lines": no_customer_lines, "value_gbp": round(no_customer_value, 2)},
        "exact_duplicate_lines_kept": {"lines": dup_lines, "value_gbp": round(dup_value, 2)},
        "sheet_overlap_2010_12_01_to_09": {
            "sheet1_rows": len(overlap["sheet1"]), "sheet2_rows": len(overlap["sheet2"]),
            "identical_distinct_rows": overlap["sheet1"] == overlap["sheet2"]},
    }
    assert int(sum(v["lines"] for v in classes.values())) == len(window)  # every window line is classified once
    assert abs(rec["net_sales_gbp"] - sum(month_net.values())) < 0.01  # type: ignore[operator]
    (dest.parent / "reconciliation.json").write_text(json.dumps(rec, indent=1), encoding="utf-8")
    return rec


def main(argv: list[str]) -> int:
    if len(argv) != 1 or not Path(argv[0]).is_file():
        print(__doc__, file=sys.stderr)
        return 2
    WORK.mkdir(parents=True, exist_ok=True)
    flat = WORK / "raw_lines.csv"
    if not flat.exists():
        print("flattening the xlsx (two sheets, about a million rows; a few minutes) ...")
        flatten(Path(argv[0]), flat)
    rec = prepare(flat, WORK / "prepared" / "online_retail_sales.csv")
    print(json.dumps({k: rec[k] for k in ("sales_lines", "gross_sales_gbp", "credit_lines", "credits_gbp",
                                          "net_sales_gbp", "orders_with_sales", "file_rows")}, indent=1))
    from tdb.app.api import Api  # imported late: the preparation above needs only the standard library
    src = WORK / "prepared" / "online_retail_sales.csv"
    api = Api()
    info = api.inspect(str(src))
    roles = {r["role"]: r["column"] for r in info["roles"] if r["column"]}
    roles["amount"] = "revenue_gbp"  # not auto-detected: the template's own name is revenue_usd
    form = {"audience": "Sales leadership of a UK online retailer", "decision": "Is net sales growing month over month, "
            "and which products carry it?", "control_total": rec["net_sales_gbp"], "out_dir": str(WORK / "out"),
            "template": "sales_growth"}
    res = api.build(str(src), roles, form)
    if not res["ok"]:
        print(res["error"], file=sys.stderr)
        return 1
    out = Path(res["out_dir"])
    copy = list(csv.DictReader((out / "sales_orders.csv").open(newline="", encoding="utf-8")))
    net = round(sum(float(r["revenue_usd"]) for r in copy), 2)
    orders = len({r["order_id"] for r in copy} - {""})
    months: dict[str, float] = defaultdict(float)
    for r in copy:
        months[r["order_date"][:7]] += float(r["revenue_usd"])
    latest, prior = sorted(months)[-1], sorted(months)[-2]
    expected = {"net_sales_gbp": rec["net_sales_gbp"], "orders": rec["orders_with_sales"],
                "latest_month": latest, "latest_net_sales_gbp": round(months[latest], 2),
                "growth_vs_prior_month": round((months[latest] - months[prior]) / months[prior], 4)}
    observed = {"net_sales_gbp": net, "orders": orders}
    ok = abs(net - float(str(rec["net_sales_gbp"]))) < 0.01 and orders == rec["orders_with_sales"]
    (WORK / "expected_kpis.json").write_text(json.dumps({"expected": expected, "workbook_csv": observed,
                                                          "csv_matches_reconciliation": ok}, indent=1), encoding="utf-8")
    print(f"workbook: {out / 'sales_growth.twb'}\nexpected KPIs: {json.dumps(expected)}\nCSV copy: {json.dumps(observed)}")
    print("reconciled: " + ("yes" if ok else "NO"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
