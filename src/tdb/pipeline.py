"""Sales pipeline rules (stdlib only): stages, win probability, weighted pipeline, win rate, bookings, slipped deals.

One implementation shared by `derive.py` (the per-opportunity columns of the workbook's CSV copy) and `data.py`
(the app's KPI cards), so the numbers in the app and in the workbook cannot drift apart.

Rules (see datasets/pipeline_opps.yaml):
- Grain: one row per opportunity. A repeated opportunity ID keeps its last row (a CRM snapshot exported twice) and
  says so in the warnings. A row without an ID is skipped. A blank amount counts as 0; a negative one counts as 0
  and is listed in the warnings.
- Status from the stage: a stage containing "won" (or Booked / Closed Won) is Won, one containing "lost" (or Dead,
  Disqualified, Closed Lost) is Lost, everything else is Open.
- Open stages are ordered along the usual funnel (Prospecting ... Commit); stages the funnel does not know follow
  in name order and are listed in the warnings.
- Win probability: the probability column when the file has one (0-1 or 0-100), else the stage default below.
  Won counts 100%, Lost 0%. Weighted pipeline = open amount x probability.
- As-of date: the as_of column, else the contract's `as_of`, else the latest created or closed date in the file
  (an open deal's close date is a forecast and never moves the as-of date).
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


def _num(raw: str | None) -> float | None:
    s = (raw or "").strip().replace(",", "").replace("$", "").replace("%", "").replace(" ", "")
    if not s:
        return None
    if s.startswith("(") and s.endswith(")"):
        s = "-" + s[1:-1]
    try:
        return float(s)
    except ValueError:
        return None


def _day(raw: str | None) -> date | None:
    ts = parse_ts(raw)
    return ts.date() if ts else None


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
    col = roles.get("as_of")
    if col:
        days = [d for d in (_day(r.get(col)) for r in rows) if d]
        if days:
            return max(days)
    if cfg.get("as_of"):
        return _day(str(cfg["as_of"]))
    found: list[date] = []
    for r in rows:
        if roles.get("created") and (d := _day(r.get(roles["created"]))):
            found.append(d)
        if status_of(r.get(roles["stage"]) or "") != OPEN and (d := _day(r.get(roles["date"]))):
            found.append(d)
    return max(found) if found else None


def classify(rows: Sequence[Mapping[str, str | None]], roles: Mapping[str, str], cfg: Mapping[str, Any]) -> Book:
    warnings: list[str] = []
    by_id: dict[str, Mapping[str, str | None]] = {}
    no_id = repeated = 0
    for r in rows:
        oid = (r.get(roles["id"]) or "").strip()
        if not oid:
            no_id += 1
            continue
        repeated += oid in by_id
        by_id[oid] = r
    if no_id:
        warnings.append(f"{no_id} row(s) without an opportunity ID were skipped.")
    if repeated:
        warnings.append(f"{repeated} opportunity ID(s) appear more than once; the last row of each is used.")

    stages = {(r.get(roles["stage"]) or "").strip() for r in by_id.values()}
    open_stages = sorted((s for s in stages if status_of(s) == OPEN),
                         key=lambda s: (_funnel_index(s) is None, _funnel_index(s) or 0, s.lower()))
    unknown = [s for s in open_stages if _funnel_index(s) is None]
    prob_col = roles.get("probability")
    has_prob = bool(prob_col) and any(_num(r.get(prob_col or "")) is not None for r in by_id.values())
    if unknown and not has_prob:
        warnings.append(f"Stage(s) {', '.join(repr(s or '(blank)') for s in unknown)} are not on the usual funnel: "
                        f"they follow the known stages and count {UNKNOWN_PROB:.0%} win probability.")
    order = {s: i + 1 for i, s in enumerate(open_stages)}
    order[CLOSED_WON], order[CLOSED_LOST] = len(open_stages) + 1, len(open_stages) + 2

    negative = 0
    opps: list[Opp] = []
    for oid, r in by_id.items():
        raw_stage = (r.get(roles["stage"]) or "").strip()
        status = status_of(raw_stage)
        amount = _num(r.get(roles["amount"])) or 0.0
        if amount < 0:
            negative += 1
            amount = 0.0
        if status == WON:
            prob = 1.0
        elif status == LOST:
            prob = 0.0
        else:
            p = _num(r.get(prob_col)) if prob_col else None
            if p is None:
                i = _funnel_index(raw_stage)
                p = FUNNEL[i][1] if i is not None else UNKNOWN_PROB
            elif p > 1:
                p = p / 100
            prob = min(max(p, 0.0), 1.0)
        name = (r.get(roles["deal"]) or "").strip() if roles.get("deal") else ""
        opps.append(Opp(
            opp_id=oid, name=name or oid,
            account=(r.get(roles["customer"]) or "").strip() if roles.get("customer") else "",
            owner=((r.get(roles["owner"]) or "").strip() if roles.get("owner") else "") or NO_OWNER,
            segment=((r.get(roles["segment"]) or "").strip() if roles.get("segment") else "") or NO_SEGMENT,
            stage=CLOSED_WON if status == WON else CLOSED_LOST if status == LOST else raw_stage,
            status=status, amount=round(amount, 2), prob=round(prob, 4),
            close=_day(r.get(roles["date"])),
            created=_day(r.get(roles["created"])) if roles.get("created") else None))
    if negative:
        warnings.append(f"{negative} opportunity amount(s) were negative and count as 0.")
    undated = sum(o.close is None for o in opps if o.status == OPEN)
    if undated:
        warnings.append(f"{undated} open deal(s) have no expected close date; they show as '{NO_DATE}'.")
    as_of = as_of_date(list(by_id.values()), roles, cfg)
    if as_of is None:
        warnings.append("No as-of date could be found, so win rate, bookings and past-due deals are not computed.")
    return Book(as_of=as_of, opps=opps, stage_order=order, warnings=warnings)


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
