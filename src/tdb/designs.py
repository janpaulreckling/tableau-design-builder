"""Three structurally different dashboard designs, a distinctness gate, and the recommender.

A design is defined by STRUCTURE (question, reading order, dominant view, drill model,
layout zones) - never by colour. Colour is applied later by the renderer from one shared
palette, so a "recoloured clone" has the same structural fingerprint and is rejected.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from typing import Any

from .brief import BriefAnalysis
from .data import VerifiedData


@dataclass
class View:
    id: str
    title: str
    kind: str  # kpi_band | ranked_bars | column_bars | action_table | part_to_whole | heatmap | headline | ...
    fields: dict[str, str]  # shelf -> role / metric (Tableau mapping uses this)
    zone: tuple[int, int, int, int]  # x, y, w, h in px on the dashboard canvas
    tableau_sheet: str | None  # existing sheet in the template it maps to, if any
    purpose: str
    sheet_candidates: list[str] = field(default_factory=list)  # fallbacks if tableau_sheet is absent
    row_scope: str = "all"  # "review": the view must cover exactly the review statuses
    sort_by: str = ""  # "severity_then_age": worst severity first, then oldest

    def sheet_options(self) -> list[str]:
        return ([self.tableau_sheet] if self.tableau_sheet else []) + self.sheet_candidates


@dataclass
class Interaction:
    kind: str  # filter | highlight | tooltip | drill
    source: str
    target: str
    on: list[str]  # roles the action passes
    description: str


@dataclass
class Design:
    key: str
    name: str
    main_question: str
    serves: str  # audience profile
    audience_label: str
    notice_first: str
    reading_order: list[str]
    dominant: str  # view id
    drill_model: str
    drill_description: str
    trade_off: str
    tags: list[str]
    views: list[View]
    interactions: list[Interaction]
    want_keywords: list[str]
    dropped_interactions: list[str] = field(default_factory=list)
    style: dict[str, str] = field(default_factory=dict)  # colours etc. - NOT structural

    def view(self, vid: str) -> View:
        return next(v for v in self.views if v.id == vid)

    @property
    def dominant_kind(self) -> str:
        return self.view(self.dominant).kind

    def fingerprint(self) -> str:
        """Hash of structure only (style deliberately excluded)."""
        struct = {
            "q": self.main_question.lower().strip(),
            "order": self.reading_order,
            "dominant": self.dominant_kind,
            "drill": self.drill_model,
            "layout": sorted((v.kind, v.zone) for v in self.views),
        }
        return hashlib.sha256(json.dumps(struct, sort_keys=True).encode()).hexdigest()[:12]

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["fingerprint"] = self.fingerprint()
        d["dominant_kind"] = self.dominant_kind
        return d


W, H = 1200, 820


def base_designs() -> list[Design]:
    a = Design(
        key="A",
        name="Review queue first",
        main_question="Which payments do I review first, and why are they stuck?",
        serves="operator",
        audience_label="Cash application / review analyst",
        notice_first="The ranked list of payments awaiting review, worst severity and oldest first",
        reading_order=["kpi_review", "queue", "by_reason", "by_aging", "match_strip"],
        dominant="queue",
        drill_model="filter-to-list",
        drill_description="Click an exception reason or aging bucket to filter the review queue to those payments.",
        trade_off="Fast triage, but the overall close status and matching performance sit low on the page.",
        tags=["action-queue", "exception-list", "aging", "table-first", "ranked-bars", "analyst",
              "operations", "drill-down"],
        views=[
            View("kpi_review", "Awaiting review", "kpi_band",
                 {"metrics": "review_items, review_usd, open_exceptions"}, (0, 56, W, 84),
                 "KPI review", "Size of today's work", sheet_candidates=["Headline"]),
            View("queue", "Review queue (severity, then oldest)", "action_table",
                 {"rows": "severity, exception, customer, id", "columns": "amount, age_days, aging"},
                 (0, 140, 700, 500), "Action_Table", "Where to start", row_scope="review",
                 sort_by="severity_then_age"),
            View("by_reason", "Cash awaiting review by exception reason", "ranked_bars",
                 {"rows": "exception", "columns": "SUM(amount) [review rows]"}, (700, 140, 500, 280),
                 "Exception queue by reason", "Why cash is stuck", row_scope="review"),
            View("by_aging", "Cash awaiting review by age", "column_bars",
                 {"columns": "aging", "rows": "SUM(amount) [review rows]"}, (700, 420, 500, 220),
                 "Unmatched cash aging", "How long it has waited", row_scope="review"),
            View("match_strip", "Matching performance (context)", "kpi_strip",
                 {"metrics": "auto_match_rate, auto_matched, cash_items"}, (0, 640, W, 180),
                 "Match rate by tier", "Secondary: how much the rules cleared",
                 sheet_candidates=["Cash flow by step"]),
        ],
        interactions=[
            Interaction("filter", "by_reason", "queue", ["exception"], "Select reason -> queue shows only it"),
            Interaction("filter", "by_aging", "queue", ["aging"], "Select bucket -> queue shows only it"),
            Interaction("drill", "queue", "erp_invoice", ["invoice_id"], "Open the ERP invoice for a payment"),
            Interaction("tooltip", "queue", "queue", ["id", "customer", "source"], "Payment detail on hover"),
        ],
        want_keywords=["review", "exception", "reason", "aging", "drill", "payment", "first", "triage"],
    )
    b = Design(
        key="B",
        name="Close status brief",
        main_question="Can we sign off the close, and what is still open?",
        serves="executive",
        audience_label="Controller / CFO",
        notice_first="A one-sentence close verdict over the share of cash by status",
        reading_order=["headline", "kpi_close", "status_split", "top_open", "footnote"],
        dominant="status_split",
        drill_model="static-summary",
        drill_description="No filtering: a fixed top-5 list and hover tooltips; the page reads the same for everyone.",
        trade_off="Readable in two minutes, but an analyst cannot work the queue from it.",
        tags=["kpi-band", "executive", "status-distribution", "summary", "bullet-chart", "period-comparison"],
        views=[
            View("headline", "Close verdict", "headline", {"text": "derived sentence"}, (0, 56, W, 84),
                 "Close status", "The answer in one sentence"),
            View("kpi_close", "Close KPIs", "kpi_band",
                 {"metrics": "cash_usd, auto_match_rate, review_usd, open_ar_usd, unapplied_cash_usd"},
                 (0, 140, W, 96), "KPI cash", "The five numbers leadership asks for"),
            View("status_split", "Where the cash stands", "part_to_whole",
                 {"columns": "SUM(amount) and COUNT by status", "color": "status"}, (0, 236, W, 214),
                 None, "Distribution across statuses"),
            View("top_open", "Five largest open items", "top_n_table",
                 {"rows": "id, customer, status, exception", "columns": "amount, age_days"},
                 (0, 450, W, 290), "Action_Table", "What specifically blocks sign-off"),
            View("footnote", "Definitions & provenance", "footnote", {"text": "metric definitions"},
                 (0, 740, W, 80), None, "Trust: where each number comes from"),
        ],
        interactions=[
            Interaction("tooltip", "status_split", "status_split", ["status"], "Count and cash per status"),
            Interaction("tooltip", "top_open", "top_open", ["exception", "aging"], "Reason and age on hover"),
        ],
        want_keywords=["sign off", "status", "close", "summary", "largest", "outstanding", "share"],
    )
    c = Design(
        key="C",
        name="Matching diagnostics",
        main_question="Where do the matching rules succeed, and where do they leave manual work?",
        serves="diagnostic",
        audience_label="Rules owner / systems analyst",
        notice_first="The tier x status matrix: dark cells show where payments pile up",
        reading_order=["matrix", "tier_rate", "exc_by_tier"],
        dominant="matrix",
        drill_model="cell-highlight-context",
        drill_description="Click a tier x status cell to highlight the exception reasons behind it in the context table.",
        trade_off="Explains the engine well, but does not say which single payment to fix next.",
        tags=["heatmap", "matrix", "diagnostics", "small-multiples", "ranked-bars", "drill-down"],
        views=[
            View("matrix", "Payments by match tier and status", "heatmap",
                 {"rows": "tier", "columns": "status", "color": "COUNT", "label": "COUNT + SUM(amount)"},
                 (0, 56, 760, 420), None, "Where rules succeed vs leave work"),
            View("tier_rate", "Auto-matched share per tier", "ranked_bars",
                 {"rows": "tier", "columns": "auto share"}, (760, 56, 440, 420), "Match rate by tier",
                 "Rule effectiveness"),
            View("exc_by_tier", "Exceptions by reason and tier (context)", "context_table",
                 {"rows": "exception", "columns": "tier", "text": "COUNT"}, (0, 476, W, 344),
                 "Exception queue by reason", "Why the leftovers happen"),
        ],
        interactions=[
            Interaction("highlight", "matrix", "exc_by_tier", ["tier", "status"],
                        "Select cell -> highlight its exception reasons"),
            Interaction("tooltip", "matrix", "matrix", ["tier", "status"], "Count and cash per cell"),
        ],
        want_keywords=["tier", "rule", "tune", "matching", "diagnos", "automation", "threshold"],
    )
    return [a, b, c]


def enforce_data_support(designs: list[Design], vd: VerifiedData) -> None:
    """Drop interactions whose fields the data cannot provide; record why."""
    for d in designs:
        keep = []
        for it in d.interactions:
            missing = [r for r in it.on if r not in vd.available_roles]
            if missing:
                d.dropped_interactions.append(
                    f"{it.description}: not offered, data has no {', '.join(missing)} field")
            else:
                keep.append(it)
        d.interactions = keep


@dataclass
class DistinctnessReport:
    ok: bool
    pairs: list[dict[str, Any]]
    rejected: list[str]


def check_distinct(designs: list[Design]) -> DistinctnessReport:
    """Every pair must differ in (question or reading order) AND dominant view AND drill model."""
    pairs, rejected = [], []
    for i, x in enumerate(designs):
        for y in designs[i + 1:]:
            q = x.main_question.strip().lower() != y.main_question.strip().lower()
            order = x.reading_order != y.reading_order
            dom = x.dominant_kind != y.dominant_kind
            drill = x.drill_model != y.drill_model
            same_struct = x.fingerprint() == y.fingerprint()
            ok = (q or order) and dom and drill and not same_struct
            pairs.append({"pair": f"{x.key}-{y.key}", "question_differs": q, "reading_order_differs": order,
                          "dominant_differs": f"{x.dominant_kind} vs {y.dominant_kind}" if dom else False,
                          "drill_differs": f"{x.drill_model} vs {y.drill_model}" if drill else False,
                          "recolour_clone": same_struct, "ok": ok})
            if not ok:
                why = "same structure, different colours only" if same_struct else "not structurally distinct"
                rejected.append(f"{y.key} rejected vs {x.key}: {why}")
    return DistinctnessReport(not rejected, pairs, rejected)


@dataclass
class Recommendation:
    key: str
    sentence: str
    scores: dict[str, dict[str, Any]]


def recommend(designs: list[Design], ba: BriefAnalysis) -> Recommendation:
    text = " ".join([ba.audience, ba.primary_decision, str(ba.raw.get("context", ""))] +
                    [w.text for w in ba.wants]).lower()
    scores: dict[str, dict[str, Any]] = {}
    for d in designs:
        audience_fit = 3 if d.serves == ba.profile else 0
        cue_score = ba.profile_scores.get(d.serves, 0)
        kw = [k for k in d.want_keywords if k in text]
        # A design that leads with something the data cannot support loses points.
        blocked = [w.text for w in ba.unsupported if any(k in w.text.lower() for k in d.want_keywords)]
        total = audience_fit + cue_score + len(kw) - len(blocked)
        scores[d.key] = {"total": total, "audience_fit": audience_fit, "profile_cues": cue_score,
                         "keyword_hits": kw, "blocked_by_missing_data": blocked}
    best = max(designs, key=lambda d: (scores[d.key]["total"], d.key == "A"))
    cues = ", ".join(ba.profile_cues.get(best.serves, [])[:3]) or "the decision wording"
    sentence = (f"{best.key} ({best.name}) fits best because the brief's audience reads as "
                f"'{ba.profile}' (cues: {cues}) and its first question - \"{ba.primary_decision}\" - "
                f"is what {best.name} puts first.")
    return Recommendation(best.key, sentence, scores)
