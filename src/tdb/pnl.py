"""P&L rules (stdlib only): category mapping, sign normalisation, scenarios, the Current and Prior windows,
margins as ratios of sums.

One implementation shared by `derive.py` (columns written into the workbook's CSV copy) and `data.py`
(the app's KPI cards), so the numbers in the app and in the workbook cannot drift apart.

Rules (see datasets/pnl_lines.yaml):
- Category: the raw category, lower-cased, is looked up in the contract's `category_map` -> Revenue, COGS, OpEx,
  D&A, Interest/Tax. Anything else is Other: kept in the file, left out of every margin, named in the warnings.
- Scenario: blank (or no scenario column) and the contract's `actual` values are Actual, its `prior` values are
  Prior year. Budget, Forecast and any other value are excluded from every number (scenarios are never summed).
- Signs: revenue becomes positive and every cost line a positive cost. `revenue_sign` / `cost_sign` auto read the
  sign of the summed Revenue and of the summed COGS (OpEx, then any cost, when there is no COGS) over the Actual
  and Prior-year rows, once for the whole file. A return or reversal keeps the opposite sign inside its category.
- Current = Actual rows in the 12 calendar months ending with the latest month of Actual data.
  Prior = the same months a year earlier: Prior-year scenario rows dated in the Current window when the file has
  any, else Actual rows dated 12 months before. Each Prior row carries the Current month it compares to.
- Comparisons vs PY are made only like for like: every Current month needs prior data, else none are shown
  (and the cards say why).
- Gross margin % = (Revenue - COGS) / Revenue. Operating income = Revenue - COGS - OpEx - D&A (EBIT, before
  interest and tax); operating margin % = Operating income / Revenue. Always ratios of sums, never averages of
  row percentages.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from .sla import parse_ts

REVENUE, COGS, OPEX, DA, INT_TAX, OTHER = "Revenue", "COGS", "OpEx", "D&A", "Interest/Tax", "Other"
CATEGORIES = [REVENUE, COGS, OPEX, DA, INT_TAX]
COSTS = [COGS, OPEX, DA, INT_TAX]          # the cost-structure view, as a share of revenue
OPERATING = {COGS, OPEX, DA}               # subtracted from revenue for operating income (EBIT)
ACTUAL, PRIOR_YEAR, EXCLUDED = "Actual", "Prior year", "Excluded"
CURRENT, PRIOR = "Current", "Prior"
WINDOW = 12
TOP_N = 10
PY_LABEL = "vs PY"
_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _num(raw: str | None) -> float:
    s = (raw or "").strip().replace(",", "").replace("$", "").replace(" ", "")
    if not s:
        return 0.0
    if s.startswith("(") and s.endswith(")"):
        s = "-" + s[1:-1]
    return float(s)


def shift(ym: str, months: int) -> str:
    """'2026-03' shifted by `months` calendar months."""
    n = int(ym[:4]) * 12 + int(ym[5:7]) - 1 + months
    return f"{n // 12}-{n % 12 + 1:02d}"


def label(ym: str) -> str:
    """'2026-03' -> 'Mar 26' (the month axis label)."""
    return f"{_MONTHS[int(ym[5:7]) - 1]} {ym[2:4]}"


def ratio(num: float, den: float) -> float | None:
    return num / den if abs(den) > 0.005 else None


@dataclass(frozen=True)
class Line:
    segment: str
    raw_category: str
    category: str      # normalised: Revenue | COGS | OpEx | D&A | Interest/Tax | Other
    scenario: str      # Actual | Prior year | Excluded
    month: str         # 'YYYY-MM' of the row's own period ('' when unreadable)
    amount: float      # sign-normalised: revenue positive, every cost line a positive cost
    comp: str          # Current | Prior | '' (not compared: excluded scenario, older history, or PY incomplete)
    month_key: str     # the Current month this row counts in or compares to ('' when comp is '')

    @property
    def revenue(self) -> float:
        return self.amount if self.category == REVENUE else 0.0

    @property
    def cogs(self) -> float:
        return self.amount if self.category == COGS else 0.0

    @property
    def cost(self) -> float:
        return self.amount if self.category in COSTS else 0.0

    @property
    def op_income(self) -> float:
        return self.revenue - (self.amount if self.category in OPERATING else 0.0)


@dataclass(frozen=True)
class Totals:
    revenue: float = 0.0
    cogs: float = 0.0
    op_income: float = 0.0

    @property
    def gm_pct(self) -> float | None:
        return ratio(self.revenue - self.cogs, self.revenue)

    @property
    def op_pct(self) -> float | None:
        return ratio(self.op_income, self.revenue)


def totals(lines: Iterable[Line]) -> Totals:
    rev = cogs = op = 0.0
    for ln in lines:
        rev, cogs, op = rev + ln.revenue, cogs + ln.cogs, op + ln.op_income
    return Totals(round(rev, 2), round(cogs, 2), round(op, 2))


@dataclass
class Pnl:
    lines: list[Line]
    months: list[str]                 # Current months with Actual data, oldest first
    py_ok: bool                       # every Current month has prior data
    py_note: str                      # "vs PY", or why there is no comparison
    revenue_factor: int
    cost_factor: int
    warnings: list[str] = field(default_factory=list)

    @property
    def window_label(self) -> str:
        if not self.months:
            return ""
        return label(self.months[0]) if len(self.months) == 1 else f"{label(self.months[0])} - {label(self.months[-1])}"

    def current(self) -> Totals:
        return totals(ln for ln in self.lines if ln.comp == CURRENT)

    def prior(self) -> Totals | None:
        return totals(ln for ln in self.lines if ln.comp == PRIOR) if self.py_ok else None

    def by(self, key: str, comp: str) -> dict[str, Totals]:
        """Totals per month_key or per segment for the Current or Prior rows."""
        groups: dict[str, list[Line]] = defaultdict(list)
        for ln in self.lines:
            if ln.comp == comp:
                groups[getattr(ln, key)].append(ln)
        return {k: totals(v) for k, v in groups.items()}

    def below_py(self, key: str) -> list[str]:
        """Months ('month_key') or segments ('segment') whose Current gross margin is below the Prior one: the
        rows the accent marks. Empty without a like-for-like prior year."""
        if not self.py_ok:
            return []
        cur, pri = self.by(key, CURRENT), self.by(key, PRIOR)
        out = []
        for k in sorted(cur):
            a, b = cur[k].gm_pct, pri[k].gm_pct if k in pri else None
            if a is not None and b is not None and round(a, 6) < round(b, 6):
                out.append(k)
        return out

    def segment_ranks(self) -> dict[str, int]:
        """1 = most Current revenue; ties by name; segments without Current revenue are not ranked."""
        rev = {k: t.revenue for k, t in self.by("segment", CURRENT).items() if k and t.revenue > 0}
        return {s: i + 1 for i, s in enumerate(sorted(rev, key=lambda s: (-rev[s], s)))}


def _lookup(cfg: Mapping[str, Any]) -> dict[str, str]:
    table: dict[str, str] = {}
    for canon, values in (cfg.get("category_map") or {}).items():
        for v in [canon, *(values or [])]:
            table[str(v).strip().lower()] = str(canon)
    return table


def _scenario(raw: str, cfg: Mapping[str, Any]) -> str:
    v = raw.strip().lower()
    sv = cfg.get("scenario_values") or {}
    if not v or v in {str(x).strip().lower() for x in sv.get("actual", [])}:
        return ACTUAL
    if v in {str(x).strip().lower() for x in sv.get("prior", [])}:
        return PRIOR_YEAR
    return EXCLUDED


def _factor(setting: str | None, total: float) -> int:
    s = str(setting or "auto").strip().lower()
    if s == "negative":
        return -1
    if s == "positive":
        return 1
    return -1 if total < 0 else 1


def classify(rows: Sequence[Mapping[str, str | None]], roles: Mapping[str, str], cfg: Mapping[str, Any]) -> Pnl:
    lookup = _lookup(cfg)
    scen_col = roles.get("scenario")
    raw: list[tuple[str, str, str, str, str, float]] = []  # segment, raw cat, cat, scenario, month, raw amount
    unmapped: dict[str, int] = defaultdict(int)
    excluded: dict[str, int] = defaultdict(int)
    undated = 0
    for r in rows:
        rc = (r.get(roles["category"]) or "").strip()
        cat = lookup.get(rc.lower(), OTHER)
        if cat == OTHER:
            unmapped[rc or "(blank)"] += 1
        sraw = (r.get(scen_col) or "") if scen_col else ""
        scen = _scenario(sraw, cfg)
        if scen == EXCLUDED:
            excluded[sraw.strip()] += 1
        ts = parse_ts(r.get(roles["date"]))
        if ts is None:
            undated += 1
        raw.append(((r.get(roles["segment"]) or "").strip(), rc, cat, scen,
                    f"{ts.year}-{ts.month:02d}" if ts else "", _num(r.get(roles["amount"]))))

    used = [x for x in raw if x[3] != EXCLUDED]
    rev_total = sum(x[5] for x in used if x[2] == REVENUE)
    cost_total = 0.0
    for cats in ([COGS], [OPEX], COSTS):
        cost_total = sum(x[5] for x in used if x[2] in cats)
        if abs(cost_total) > 0.005:
            break
    rf, cf = _factor(cfg.get("revenue_sign"), rev_total), _factor(cfg.get("cost_sign"), cost_total)

    actual_months = sorted({x[4] for x in raw if x[3] == ACTUAL and x[4]})
    months: list[str] = []
    if actual_months:
        first = shift(actual_months[-1], -(WINDOW - 1))
        months = [m for m in actual_months if m >= first]
    current = set(months)
    use_py_rows = any(x[3] == PRIOR_YEAR for x in raw)

    def placement(scen: str, month: str) -> tuple[str, str]:
        if not month or scen == EXCLUDED:
            return "", ""
        if scen == ACTUAL and month in current:
            return CURRENT, month
        if use_py_rows:
            return (PRIOR, month) if scen == PRIOR_YEAR and month in current else ("", "")
        aligned = shift(month, WINDOW)
        return (PRIOR, aligned) if scen == ACTUAL and aligned in current else ("", "")

    placed = [placement(x[3], x[4]) for x in raw]
    prior_months = {mk for comp, mk in placed if comp == PRIOR}
    py_ok = bool(months) and current <= prior_months
    if py_ok:
        note = PY_LABEL
    elif not prior_months:
        note = "No prior year in the file"
    else:
        note = f"PY has {len(prior_months & current)} of {len(months)} months"
    lines = []
    for x, (comp, mk) in zip(raw, placed, strict=True):
        if comp == PRIOR and not py_ok:
            comp, mk = "", ""  # never compare a full year with a partial one
        factor = rf if x[2] == REVENUE else cf if x[2] in COSTS else 1
        lines.append(Line(x[0], x[1], x[2], x[3], x[4], round(x[5] * factor, 2) + 0.0, comp, mk))  # never -0

    warnings = []
    if unmapped:
        names = ", ".join(f"'{k}' ({n} rows)" for k, n in sorted(unmapped.items()))
        warnings.append(f"Categories not in the contract's category_map were counted as Other and left out of "
                        f"every margin: {names}.")
    if excluded:
        names = ", ".join(f"'{k}' ({n} rows)" for k, n in sorted(excluded.items()))
        warnings.append(f"Scenario rows other than Actual and Prior year were excluded from every number: {names}.")
    if undated:
        warnings.append(f"{undated} rows have no readable period date and were left out.")
    if months and not py_ok:
        warnings.append(f"No like-for-like prior year ({note.lower()}), so the dashboard shows no comparison vs PY.")
    return Pnl(lines, months, py_ok, note, rf, cf, warnings)


def compute_metrics(rows: Sequence[Mapping[str, str | None]], roles: Mapping[str, str],
                    cfg: Mapping[str, Any]) -> dict[str, Any]:
    """revenue, gm_pct, op_pct (None without revenue), op_income for the Current window, each with its prior-year
    value under '<key>_py' (None without a like-for-like prior year), plus the classification itself."""
    p = classify(rows, roles, cfg)
    cur, pri = p.current(), p.prior()
    return {"revenue": cur.revenue, "gm_pct": cur.gm_pct, "op_pct": cur.op_pct, "op_income": cur.op_income,
            "revenue_py": pri.revenue if pri else None, "gm_pct_py": pri.gm_pct if pri else None,
            "op_pct_py": pri.op_pct if pri else None, "op_income_py": pri.op_income if pri else None, "pnl": p}
