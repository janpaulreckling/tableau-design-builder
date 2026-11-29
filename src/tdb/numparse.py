"""Strict number and probability parsing shared by every entry point (CLI jobs, the desktop app, the workbook's CSV copy).

Stdlib only, so the rule modules (pipeline, saas, pnl, receivables) can use it.

Supported number formats (US / ISO conventions, nothing locale-guessed):
  1234.56   1,234.56   $1,234.56   -1234.56   (1,234.56) = negative   1.5e6
Rejected with an error, never reinterpreted: '1.234,56' and '1,5' (comma decimals), '12,34' (bad grouping),
'nan', 'inf', text.

Probabilities (a column-level convention, never decided row by row):
  '25%'  -> 0.25 always (an explicit percent sign keeps its meaning; '0.5%' is 0.005)
  '0.25' -> 0.25 when the column's unit is `fraction` (0-1), 0.0025 when it is `percent` (percentage points 0-100)
  ''     -> None (missing: the caller decides, e.g. a stage default); '0' is a real zero.
The unit of the bare numbers comes from the contract or the user (`probability_unit: fraction | percent`). With
`auto`, a column whose bare numbers exceed 1 is read as percentage points; a column whose bare numbers are all
between 0 and 1 is ambiguous and must be resolved explicitly.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable
from dataclasses import dataclass

FRACTION, PERCENT, AUTO = "fraction", "percent", "auto"
PROBABILITY_UNITS = (FRACTION, PERCENT)
NUMBER_FORMATS = "1234.56, 1,234.56, $1,234.56, -1234.56 or (1,234.56)"
_NUMBER = re.compile(r"^[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)?(?:\.\d+)?(?:[eE][+-]?\d+)?$")


class InputValueError(ValueError):
    """A value that cannot be read under the stated conventions; the message names the row and column when known."""


def _where(row: int | None, column: str | None) -> str:
    parts = ([f"row {row}"] if row is not None else []) + ([f"column '{column}'"] if column else [])
    return (", ".join(parts) + ": ") if parts else ""


def parse_amount(raw: str | None, row: int | None = None, column: str | None = None) -> float | None:
    """A number written the way finance exports write it; None for blank. Raises InputValueError otherwise."""
    s = (raw or "").strip().replace("$", "").replace(" ", "").replace(" ", "")
    if not s:
        return None
    neg = s.startswith("(") and s.endswith(")")
    if neg:
        s = s[1:-1]
    if s.startswith("-$") or s.startswith("+$"):  # '-$1,234' after '$' removal is already '-1,234'
        s = s[0] + s[2:]
    if not s or (neg and s[0] in "+-") or not any(c.isdigit() for c in s) or not _NUMBER.match(s):
        raise InputValueError(f"{_where(row, column)}'{(raw or '').strip()}' is not a number in a supported format "
                              f"({NUMBER_FORMATS}). Comma decimals such as 1.234,56 are not supported.")
    v = float(s.replace(",", ""))
    if not math.isfinite(v):
        raise InputValueError(f"{_where(row, column)}'{(raw or '').strip()}' is not a finite number.")
    return -v if neg else v


def amount_or_zero(raw: str | None, row: int | None = None, column: str | None = None) -> float:
    v = parse_amount(raw, row, column)
    return 0.0 if v is None else v


@dataclass(frozen=True)
class ProbToken:
    value: float        # as written, without the percent sign
    has_pct: bool


def probability_token(raw: str | None, row: int | None = None, column: str | None = None) -> ProbToken | None:
    """'25%' -> (25, True), '0.25' -> (0.25, False), '' -> None. Rejects text, non-finite and negative values."""
    s = (raw or "").strip()
    if not s:
        return None
    has_pct = s.endswith("%")
    body = s[:-1].strip() if has_pct else s
    try:
        v = parse_amount(body, row, column) if body else None
    except InputValueError:
        v = None
    if v is None or body.startswith("("):
        raise InputValueError(f"{_where(row, column)}'{s}' is not a probability. Use 0.25, 25 or 25%.")
    if v < 0:
        raise InputValueError(f"{_where(row, column)}'{s}' is negative; a probability is between 0% and 100%.")
    if has_pct and v > 100:
        raise InputValueError(f"{_where(row, column)}'{s}' is above 100%.")
    return ProbToken(v, has_pct)


@dataclass(frozen=True)
class ProbabilityUnit:
    """How a probability column's bare numbers (without '%') are read."""
    unit: str | None    # fraction | percent | None (no bare non-zero number, so the unit does not matter)
    source: str         # plain-English reason, shown as an assumption
    ambiguous: bool = False

    def describe(self, column: str) -> str:
        if self.unit is None:
            return f"Probability column '{column}': {self.source}."
        what = "fractions (0.25 = 25%)" if self.unit == FRACTION else "percentage points (25 = 25%)"
        return f"Probability column '{column}': numbers without a % sign are read as {what}; {self.source}."


def resolve_probability_unit(values: Iterable[tuple[int, str | None]], configured: str | None,
                             column: str) -> ProbabilityUnit:
    """Decide the unit once for the whole column. `values` are (row number, raw text).

    Raises InputValueError for malformed or out-of-range values and for a column that mixes '25%' with bare numbers.
    Returns ambiguous=True (unit None) when `configured` is auto and every bare number lies between 0 and 1, or when
    values above 1 sit next to non-zero values below 1 (mixed scales)."""
    cfg = (configured or AUTO).strip().lower()
    if cfg not in (*PROBABILITY_UNITS, AUTO):
        raise InputValueError(f"probability_unit '{configured}' is not one of fraction, percent, auto.")
    pct_rows: list[int] = []
    bare: list[tuple[int, float]] = []
    for row, raw in values:
        tok = probability_token(raw, row, column)
        if tok is None:
            continue
        if tok.has_pct:
            pct_rows.append(row)
        elif tok.value != 0:  # a bare 0 means 0 in any unit
            bare.append((row, tok.value))
    if pct_rows and bare:
        raise InputValueError(
            f"Column '{column}' mixes percentages with a % sign (row {pct_rows[0]}) and plain numbers "
            f"(row {bare[0][0]}: {bare[0][1]:g}). Write every probability the same way, e.g. all as 25% or all as 0.25.")
    if not bare:
        return ProbabilityUnit(None, "every value carries a % sign" if pct_rows else "no probability values to read")
    top_row, top = max(bare, key=lambda t: t[1])
    if cfg == FRACTION and top > 1:
        raise InputValueError(f"row {top_row}, column '{column}': {top:g} is above 1, but the column is set to fractions "
                              "(0-1). Choose percentage points (0-100) instead.")
    if top > 100:
        raise InputValueError(f"row {top_row}, column '{column}': {top:g} is above 100.")
    if cfg in PROBABILITY_UNITS:
        return ProbabilityUnit(cfg, "set explicitly")
    if top > 1:
        small = next(((r, v) for r, v in bare if v < 1), None)
        if small:  # 0.5 next to 50: a 0.5% deal, or a fraction slipped into a percent column? Never guessed.
            return ProbabilityUnit(None, f"values go up to {top:g} (row {top_row}) but row {small[0]} holds "
                                   f"{small[1]:g}, which could be a fraction written into a percent column",
                                   ambiguous=True)
        return ProbabilityUnit(PERCENT, f"detected because values go up to {top:g} (row {top_row})")
    return ProbabilityUnit(None, "every number is between 0 and 1, so it could be fractions or percentage points",
                           ambiguous=True)


def probability(raw: str | None, unit: str | None, row: int | None = None, column: str | None = None) -> float | None:
    """0..1 from one value under the column's unit; None for blank. A bare non-zero number needs a unit."""
    tok = probability_token(raw, row, column)
    if tok is None:
        return None
    if tok.has_pct:
        return tok.value / 100
    if tok.value == 0:
        return 0.0
    if unit == FRACTION:
        if tok.value > 1:
            raise InputValueError(f"{_where(row, column)}{tok.value:g} is above 1 for a fraction column.")
        return tok.value
    if unit == PERCENT:
        if tok.value > 100:
            raise InputValueError(f"{_where(row, column)}{tok.value:g} is above 100.")
        return tok.value / 100
    raise InputValueError(f"{_where(row, column)}the unit of '{(raw or '').strip()}' is not set "
                          "(fraction or percent).")
