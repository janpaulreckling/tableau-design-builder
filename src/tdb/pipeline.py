"""Sales pipeline rules (stdlib only): stages, win probability, weighted pipeline, win rate, bookings, slipped deals.

One implementation shared by `derive.py` (the per-opportunity columns of the workbook's CSV copy) and `data.py`
(the app's KPI cards), so the numbers in the app and in the workbook cannot drift apart.

Rules (see datasets/pipeline_opps.yaml):
- Grain: one row per opportunity. Exact duplicate rows collapse silently. A repeated ID whose rows differ is resolved
  by the mapped last-modified column (`updated` role: the latest timestamp wins); without one, the contract or the
  user must name a `duplicate_policy` (`last_row`: the file lists history oldest first; `exclude`: leave those IDs
  out). CSV order alone is never taken as recency. A row without an ID is skipped. A blank amount counts as 0; a
  negative one counts as 0 and is listed in the warnings; text in the amount column is an error.
- Status from the stage: a stage containing "won" (or Booked / Closed Won) is Won, one containing "lost" (or Dead,
  Disqualified, Closed Lost) is Lost, everything else is Open.
- Open stages are ordered along the usual funnel (Prospecting ... Commit); stages the funnel does not know follow
  in name order and are listed in the warnings.
- Win probability: the probability column when the row has a value, read under one column-level unit
  (src/tdb/numparse.py: '25%' is always 25%; bare numbers are fractions or percentage points per `probability_unit`).
  A blank value is missing, not 0: it takes the stage default below, and the assumptions say how many deals did.
  Won counts 100%, Lost 0%. Weighted pipeline = open amount x probability.
- As-of date: the as_of column, else the contract's `as_of` (the app's override), else the latest created or closed
  date in the file (an open deal's close date is a forecast and never moves the as-of date). Its source is reported.
- Past due (slipped): an open deal whose expected close date is before the as-of date.
- Close-month buckets for open deals: Past due, then the as-of month and the next months up to HORIZON, then Later.
- Recent window: deals closed in the 90 days ending on the as-of date; the prior window is the 90 days before.
  Win rate = won / (won + lost) by count, bookings = won amount, each with the prior window as the comparison.
- Coverage = open pipeline / bookings of the recent window (how many 90-day runs of bookings sit in the pipeline).
- Sparklines: bookings and win rate per close month over the SPARK_MONTHS full months before the as-of month (the
  as-of month is incomplete, so it never ends a trend line on a false dip).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from . import numparse
from .numparse import InputValueError
from .pnl import label, shift
from .sla import parse_ts

OPEN, WON, LOST = "Open", "Won", "Lost"
CLOSED_WON, CLOSED_LOST = "Closed Won", "Closed Lost"
WINDOW_DAYS = 90
HORIZON = 6          # close-month columns after "Past due": the as-of month and the 5 after it
SPARK_MONTHS = 12
TOP_N = 10
LABEL_MAX = 21     # characters a 1280px dashboard row header shows before Tableau cuts the label
PAST_DUE, LATER, NO_DATE = "Past due", "Later", "No close date"
NO_SEGMENT, NO_OWNER = "All deals", "Unassigned"
# the usual funnel, in order, with a default win probability (Salesforce's standard stage defaults)
FUNNEL: list[tuple[str, float]] = [
    ("prospecting", 0.10), ("qualification", 0.20), ("qualified", 0.20), ("discovery", 0.25),
    ("needs analysis", 0.30), ("value proposition", 0.40), ("demo", 0.40), ("solution", 0.40),
    ("id. decision makers", 0.50), ("perception analysis", 0.60), ("proposal", 0.60), ("proposal/price quote", 0.75),
    ("quote", 0.75), ("negotiation", 0.80), ("negotiation/review", 0.90), ("commit", 0.90), ("verbal", 0.90),
]
UNKNOWN_PROB = 0.5
_WON_WORDS, _LOST_WORDS = {"booked", "closed won", "won"}, {"dead", "disqualified", "closed lost", "lost"}
DUPLICATE_POLICIES = ("last_row", "exclude")
PROB_FILE, PROB_STAGE, PROB_FALLBACK, PROB_CLOSED = "file", "stage default", "unknown-stage default", "closed"


class DuplicateIdError(InputValueError):
    """Repeated opportunity IDs whose rows differ and no trustworthy way to pick one."""


def _day(raw: str | None) -> date | None:
    ts = parse_ts(raw)
    return ts.date() if ts else None


def _strict_day(raw: str | None, row: int, column: str) -> date | None:
    """Blank is None; a value that is not ISO (2026-03-31) or US (3/31/2026) is an error, never 'no date'."""
    if not (raw or "").strip():
        return None
    d = _day(raw)
    if d is None:
        raise InputValueError(f"row {row}, column '{column}': '{(raw or '').strip()}' is not a supported date "
                              "(2026-03-31 or 3/31/2026; day-first dates such as 31/03/2026 are not read).")
    return d


def status_of(stage: str) -> str:
    s = stage.strip().lower()
    if s in _WON_WORDS or "won" in s.split():
        return WON
    if s in _LOST_WORDS or "lost" in s.split():
        return LOST
    return OPEN


def _funnel_index(stage: str) -> int | None:
    s = stage.strip().lower()
    for i, (key, _) in enumerate(FUNNEL):
        if s == key:
            return i
    for i, (key, _) in enumerate(FUNNEL):
        if s.startswith(key) or key.startswith(s):
            return i
    return None


@dataclass(frozen=True)
class Opp:
    opp_id: str
    name: str
    account: str
    owner: str
    segment: str
    stage: str          # as written in the file (trimmed); Closed Won / Closed Lost for closed deals
    status: str         # Open | Won | Lost
    amount: float
    prob: float         # 0..1
    close: date | None
    created: date | None
    prob_source: str = PROB_FILE   # file | stage default | unknown-stage default | closed

    @property
    def open_amt(self) -> float:
        return self.amount if self.status == OPEN else 0.0

    @property
    def weighted(self) -> float:
        return round(self.open_amt * self.prob, 2)


@dataclass
class Book:
    as_of: date | None
    opps: list[Opp]
    stage_order: dict[str, int]                  # open stage -> 1..n along the funnel; Closed Won/Lost after
    warnings: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)  # material rules applied, in business language
    as_of_source: str = ""
    prob_unit: numparse.ProbabilityUnit | None = None
    source_rows: dict[str, Mapping[str, str | None]] = field(default_factory=dict)  # ID -> the row used

    # windows ---------------------------------------------------------------------------------------------------
    def closed_back(self, o: Opp) -> int | None:
        """0 = closed in the recent 90 days, 1 = in the 90 days before, None = open, undated or older."""
        if o.status == OPEN or o.close is None or self.as_of is None:
            return None
        age = (self.as_of - o.close).days
        if 0 <= age < WINDOW_DAYS:
            return 0
        if WINDOW_DAYS <= age < 2 * WINDOW_DAYS:
            return 1
        return None

    def window_label(self) -> str:
        if self.as_of is None:
            return "no as-of date"
        start = self.as_of - timedelta(days=WINDOW_DAYS - 1)
        return f"closed {start:%b} {start.day} - {self.as_of:%b} {self.as_of.day}, {self.as_of.year}"

    def _closed(self, back: int) -> list[Opp]:
        return [o for o in self.opps if self.closed_back(o) == back]

    def win_rate(self, back: int = 0) -> float | None:
        closed = self._closed(back)
        return sum(o.status == WON for o in closed) / len(closed) if closed else None

    def won_lost(self, back: int = 0) -> tuple[int, int]:
        closed = self._closed(back)
        won = sum(o.status == WON for o in closed)
        return won, len(closed) - won

    def bookings(self, back: int = 0) -> float:
        return round(sum(o.amount for o in self._closed(back) if o.status == WON), 2)

    # open pipeline ---------------------------------------------------------------------------------------------
    def open_opps(self) -> list[Opp]:
        return [o for o in self.opps if o.status == OPEN]

    def open_pipeline(self) -> float:
        return round(sum(o.open_amt for o in self.opps), 2)

    def weighted_pipeline(self) -> float:
        return round(sum(o.weighted for o in self.opps), 2)

    def past_due(self, o: Opp) -> bool:
        return o.status == OPEN and o.close is not None and self.as_of is not None and o.close < self.as_of

    def close_bucket(self, o: Opp) -> tuple[int, str]:
        """(order, label) of an open deal's expected close: 0 Past due, 1..HORIZON the months from the as-of month,
        HORIZON + 1 Later, HORIZON + 2 no close date. Closed deals get (-1, '')."""
        if o.status != OPEN:
            return -1, ""
        if o.close is None or self.as_of is None:
            return HORIZON + 2, NO_DATE
        if self.past_due(o):
            return 0, PAST_DUE
        k = (o.close.year - self.as_of.year) * 12 + o.close.month - self.as_of.month
        return (k + 1, label(o.close.strftime("%Y-%m"))) if k < HORIZON else (HORIZON + 1, LATER)

    def coverage(self) -> float | None:
        b = self.bookings(0)
        return round(self.open_pipeline() / b, 2) if b > 0 else None

    def deal_ranks(self) -> dict[str, int]:
        """1 = the largest open deal; equal amounts order by name, then ID."""
        ordered = sorted(self.open_opps(), key=lambda o: (-o.amount, o.name, o.opp_id))
        return {o.opp_id: i + 1 for i, o in enumerate(ordered) if o.amount > 0}

    def deal_labels(self) -> dict[str, str]:
        """Short, unique bar labels (a dashboard row header shows about LABEL_MAX characters): the account, with
        (1), (2) ... by deal size when the account has several open deals; the deal name when the file has no account;
        cut to fit with an ellipsis, and the ID added if two open deals would still share a label. A closed deal is
        never a bar, so only open deals count. The full opportunity name stays in the tooltip."""
        def cut(text: str, room: int) -> str:
            return text if len(text) <= room else text[:room - 1].rstrip(" -·") + "…"

        by_account: dict[str, list[Opp]] = {}
        for o in self.open_opps():
            if o.account:
                by_account.setdefault(o.account, []).append(o)
        nth: dict[str, int] = {}
        for deals in by_account.values():
            if len(deals) > 1:
                for i, o in enumerate(sorted(deals, key=lambda o: (-o.amount, o.opp_id))):
                    nth[o.opp_id] = i + 1
        base: dict[str, str] = {}
        for o in self.opps:
            if o.opp_id in nth:
                suffix = f" ({nth[o.opp_id]})"
                base[o.opp_id] = cut(o.account, LABEL_MAX - len(suffix)) + suffix
            else:
                base[o.opp_id] = cut(o.account or o.name, LABEL_MAX)
        open_ids = {o.opp_id for o in self.open_opps()}
        seen: dict[str, int] = {}
        for k in open_ids:
            seen[base[k]] = seen.get(base[k], 0) + 1
        return {k: f"{t} ({k})" if k in open_ids and seen[t] > 1 else t for k, t in base.items()}

    # sparkline months ------------------------------------------------------------------------------------------
    def spark_months(self) -> list[str]:
        """'YYYY-MM' of the SPARK_MONTHS full months before the as-of month."""
        if self.as_of is None:
            return []
        cur = self.as_of.strftime("%Y-%m")
        return [shift(cur, -k) for k in range(SPARK_MONTHS, 0, -1)]


def as_of_date(rows: Sequence[Mapping[str, str | None]], roles: Mapping[str, str], cfg: Mapping[str, Any]) -> date | None:
    return as_of_with_source(rows, roles, cfg)[0]


def as_of_with_source(rows: Sequence[Mapping[str, str | None]], roles: Mapping[str, str],
                      cfg: Mapping[str, Any]) -> tuple[date | None, str]:
    """The as-of date and where it came from (shown next to it in the app and the handoff). A date set explicitly
    (the app's override, or the contract) wins over an as-of column."""
    col = roles.get("as_of")
    if cfg.get("as_of"):
        d = _day(str(cfg["as_of"]))
        if d is None:
            raise InputValueError(f"The as-of date '{cfg['as_of']}' is not a date such as 2026-03-31.")
        return d, "set explicitly"
    if col:
        days = [d for d in (_day(r.get(col)) for r in rows) if d]
        if days:
            return max(days), f"the latest value in column '{col}'"
    found: list[date] = []
    for r in rows:
        if roles.get("created") and (d := _day(r.get(roles["created"]))):
            found.append(d)
        if status_of(r.get(roles["stage"]) or "") != OPEN and (d := _day(r.get(roles["date"]))):
            found.append(d)
    if not found:
        return None, "not found"
    return max(found), "inferred: the latest created or closed date in the file"


def _dedupe(rows: Sequence[Mapping[str, str | None]], roles: Mapping[str, str], cfg: Mapping[str, Any],
            assumptions: list[str], warnings: list[str]) -> dict[str, tuple[int, Mapping[str, str | None]]]:
    """opportunity ID -> (CSV row number, row), after the duplicate rules in the module docstring."""
    groups: dict[str, list[tuple[int, Mapping[str, str | None]]]] = {}
    no_id = 0
    for n, r in enumerate(rows, start=2):
        oid = (r.get(roles["id"]) or "").strip()
        if not oid:
            no_id += 1
            continue
        groups.setdefault(oid, []).append((n, r))
    if no_id:
        warnings.append(f"{no_id} row(s) without an opportunity ID were skipped.")
    exact = 0
    conflicts: dict[str, list[tuple[int, Mapping[str, str | None]]]] = {}
    for oid, g in groups.items():
        if len(g) > 1:
            distinct = {tuple(sorted((k, (v or "").strip()) for k, v in r.items() if k)) for _, r in g}
            if len(distinct) == 1:
                exact += len(g) - 1
                groups[oid] = [g[-1]]
            else:
                conflicts[oid] = g
    if exact:
        assumptions.append(f"{exact} exact duplicate row(s) (identical in every column) were counted once.")
    if not conflicts:
        return {k: g[0] for k, g in groups.items()}

    upd = roles.get("updated")
    policy = (cfg.get("duplicate_policy") or "").strip().lower() or None
    if policy and policy not in DUPLICATE_POLICIES:
        raise InputValueError(f"duplicate_policy '{policy}' is not one of {', '.join(DUPLICATE_POLICIES)}.")
    unresolved: dict[str, list[tuple[int, Mapping[str, str | None]]]] = {}
    by_update = 0
    for oid, g in conflicts.items():
        if upd:
            stamps = [(parse_ts(r.get(upd)), n, r) for n, r in g]
            if all(t is not None for t, _, _ in stamps):
                latest = max(t for t, _, _ in stamps if t is not None)
                top = [(n, r) for t, n, r in stamps if t == latest]
                if len(top) == 1:
                    groups[oid] = top
                    by_update += 1
                    continue
        unresolved[oid] = g
    if by_update:
        assumptions.append(f"{by_update} opportunity ID(s) appear more than once; the row with the latest "
                           f"'{upd}' was used for each.")
    if unresolved:
        ids = ", ".join(sorted(unresolved)[:3]) + (" ..." if len(unresolved) > 3 else "")
        if policy is None:
            hint = f" or give every row a readable '{upd}' timestamp" if upd else \
                " or map a last-modified column so the latest version can be picked"
            raise DuplicateIdError(
                f"{len(unresolved)} opportunity ID(s) appear more than once with different values ({ids}). "
                f"Choose how to resolve them: use the last row in the file (only if the export lists history "
                f"oldest first) or exclude those opportunities{hint}.")
        if policy == "last_row":
            for oid, g in unresolved.items():
                groups[oid] = [g[-1]]
            assumptions.append(f"{len(unresolved)} opportunity ID(s) appear more than once with different values "
                               f"({ids}); the last row in the file was used, as chosen (the export is taken to list "
                               "history oldest first).")
        else:
            for oid in unresolved:
                del groups[oid]
            assumptions.append(f"{len(unresolved)} opportunity ID(s) appear more than once with different values "
                               f"({ids}); they were excluded from every figure, as chosen.")
    return {k: g[0] for k, g in groups.items()}


def _resolve_unit(by_id: Mapping[str, tuple[int, Mapping[str, str | None]]], roles: Mapping[str, str],
                  cfg: Mapping[str, Any]) -> tuple[numparse.ProbabilityUnit, list[tuple[int, str | None]]]:
    """The probability unit, decided once over the OPEN deals left after duplicate resolution (closed deals take
    1 or 0 from their stage, so their values never decide the unit)."""
    prob_col = roles["probability"]
    open_vals = [(n, r.get(prob_col)) for n, r in by_id.values() if status_of(r.get(roles["stage"]) or "") == OPEN]
    return numparse.resolve_probability_unit(open_vals, cfg.get("probability_unit"), prob_col), open_vals


def probability_unit(rows: Sequence[Mapping[str, str | None]], roles: Mapping[str, str],
                     cfg: Mapping[str, Any]) -> numparse.ProbabilityUnit | None:
    """The unit classify() will use, for the app's pre-build questions (same rows, same rule). None without a
    probability column. Raises DuplicateIdError when duplicates need a policy first, InputValueError on bad values."""
    if not roles.get("probability"):
        return None
    return _resolve_unit(_dedupe(rows, roles, cfg, [], []), roles, cfg)[0]


def classify(rows: Sequence[Mapping[str, str | None]], roles: Mapping[str, str], cfg: Mapping[str, Any]) -> Book:
    warnings: list[str] = []
    assumptions: list[str] = []
    by_id = _dedupe(rows, roles, cfg, assumptions, warnings)

    stages = {(r.get(roles["stage"]) or "").strip() for _, r in by_id.values()}
    open_stages = sorted((s for s in stages if status_of(s) == OPEN),
                         key=lambda s: (_funnel_index(s) is None, _funnel_index(s) or 0, s.lower()))
    order = {s: i + 1 for i, s in enumerate(open_stages)}
    order[CLOSED_WON], order[CLOSED_LOST] = len(open_stages) + 1, len(open_stages) + 2

    prob_col = roles.get("probability") or ""
    unit: numparse.ProbabilityUnit | None = None
    if prob_col:
        unit, open_vals = _resolve_unit(by_id, roles, cfg)
        if unit.ambiguous:
            raise InputValueError(
                f"Column '{prob_col}': {unit.source}, so it could mean fractions (0.25 = 25%) or percentage points "
                "(0.25 = 0.25%). Choose the unit (probability_unit: fraction or percent).")
        if unit.unit is not None or any((v or "").strip() for _, v in open_vals):
            assumptions.append(unit.describe(prob_col))

    negative = 0
    defaults: dict[str, int] = {}
    fallback: dict[str, int] = {}
    opps: list[Opp] = []
    amt_col, date_col = roles["amount"], roles["date"]
    for oid, (n, r) in by_id.items():
        raw_stage = (r.get(roles["stage"]) or "").strip()
        status = status_of(raw_stage)
        amount = numparse.amount_or_zero(r.get(amt_col), n, amt_col)
        if amount < 0:
            negative += 1
            amount = 0.0
        source = PROB_CLOSED
        if status == WON:
            prob = 1.0
        elif status == LOST:
            prob = 0.0
        else:
            p = numparse.probability(r.get(prob_col), unit.unit if unit else None, n, prob_col) if prob_col else None
            source = PROB_FILE
            if p is None:
                i = _funnel_index(raw_stage)
                if i is not None:
                    p, source = FUNNEL[i][1], PROB_STAGE
                    defaults[raw_stage] = defaults.get(raw_stage, 0) + 1
                else:
                    p, source = UNKNOWN_PROB, PROB_FALLBACK
                    fallback[raw_stage or "(blank)"] = fallback.get(raw_stage or "(blank)", 0) + 1
            prob = p
        name = (r.get(roles["deal"]) or "").strip() if roles.get("deal") else ""
        opps.append(Opp(
            opp_id=oid, name=name or oid,
            account=(r.get(roles["customer"]) or "").strip() if roles.get("customer") else "",
            owner=((r.get(roles["owner"]) or "").strip() if roles.get("owner") else "") or NO_OWNER,
            segment=((r.get(roles["segment"]) or "").strip() if roles.get("segment") else "") or NO_SEGMENT,
            stage=CLOSED_WON if status == WON else CLOSED_LOST if status == LOST else raw_stage,
            status=status, amount=round(amount, 2), prob=round(prob, 6),
            close=_strict_day(r.get(date_col), n, date_col),
            created=_strict_day(r.get(roles["created"]), n, roles["created"]) if roles.get("created") else None,
            prob_source=source))
    if defaults:
        stage_list = ", ".join(f"{s} {FUNNEL[_funnel_index(s) or 0][1]:.0%} ({c})" for s, c in
                               sorted(defaults.items(), key=lambda t: _funnel_index(t[0]) or 0))
        why = "have no probability in the file" if prob_col else "have no probability column"
        assumptions.append(f"{sum(defaults.values())} open deal(s) {why}; the standard stage default was used: "
                           f"{stage_list}.")
    if fallback:
        assumptions.append(f"{sum(fallback.values())} open deal(s) in stage(s) "
                           f"{', '.join(repr(s) for s in sorted(fallback))} have no probability and no standard "
                           f"default; they count {UNKNOWN_PROB:.0%}.")
    unknown = [s for s in open_stages if _funnel_index(s) is None]
    if unknown:
        warnings.append(f"Stage(s) {', '.join(repr(s or '(blank)') for s in unknown)} are not on the usual funnel; "
                        "they are listed after the known stages.")
    if negative:
        warnings.append(f"{negative} opportunity amount(s) were negative and count as 0.")
    undated = sum(o.close is None for o in opps if o.status == OPEN)
    if undated:
        warnings.append(f"{undated} open deal(s) have no expected close date; they show as '{NO_DATE}'.")
    as_of, as_of_src = as_of_with_source([r for _, r in by_id.values()], roles, cfg)
    if as_of is None:
        warnings.append("No as-of date could be found, so win rate, bookings and past-due deals are not computed.")
    return Book(as_of=as_of, opps=opps, stage_order=order, warnings=warnings, assumptions=assumptions,
                as_of_source=as_of_src, prob_unit=unit, source_rows={k: r for k, (_, r) in by_id.items()})


def compute_metrics(rows: Sequence[Mapping[str, str | None]], roles: Mapping[str, str],
                    cfg: Mapping[str, Any]) -> dict[str, Any]:
    """open_pipeline, weighted_pipeline, win_rate and bookings (each with '<key>_prior' for the 90 days before;
    None when not computable), coverage, counts, plus the book itself."""
    b = classify(rows, roles, cfg)
    won, lost = b.won_lost(0)
    has_window = b.as_of is not None
    return {
        "open_pipeline": b.open_pipeline(), "open_pipeline_prior": None,
        "weighted_pipeline": b.weighted_pipeline(), "weighted_pipeline_prior": None,
        "win_rate": b.win_rate(0), "win_rate_prior": b.win_rate(1),
        "bookings": b.bookings(0) if has_window else None,
        "bookings_prior": b.bookings(1) if has_window and any(b.closed_back(o) == 1 for o in b.opps) else None,
        "coverage": b.coverage(), "open_count": len(b.open_opps()), "won": won, "lost": lost,
        "past_due_count": sum(b.past_due(o) for o in b.opps),
        "past_due_amt": round(sum(o.amount for o in b.opps if b.past_due(o)), 2), "book": b}
