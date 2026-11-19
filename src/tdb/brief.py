"""Read a dashboard brief and analyse it against the verified data.

The analysis is deterministic (keyword lexicons), so the same brief always yields the
same audience profile and recommendation, and every inference is shown with its cue.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .data import VerifiedData

# audience profile -> cue words (matched on word stems in audience + decision + context)
PROFILES: dict[str, list[str]] = {
    "operator": [
        "analyst", "accountant", "specialist", "clerk", "reviewer", "review queue", "work the",
        "start", "today", "triage", "queue", "investigate", "ar team", "cash application",
    ],
    "executive": [
        "cfo", "controller", "executive", "leadership", "vp", "director", "board", "sign off",
        "sign-off", "close on time", "summary", "at a glance", "brief", "status",
    ],
    "diagnostic": [
        "rule", "rules", "matching logic", "tune", "tuning", "threshold", "automation", "engineer",
        "systems analyst", "diagnos", "tier", "false positive", "match rate", "improve matching",
    ],
}

# requested capability -> what the data must provide
WANT_RULES: list[tuple[str, dict[str, Any]]] = [
    (r"aging|age|oldest|days open", {"roles": ["aging"]}),
    (r"exception|reason", {"roles": ["exception"]}),
    (r"tier|rule", {"roles": ["tier"]}),
    (r"status", {"roles": ["status"]}),
    (r"customer|payer", {"roles": ["customer"]}),
    (r"severity|priority", {"roles": ["severity"]}),
    (r"drill.*(invoice)|invoice", {"roles": ["invoice_id"]}),
    (r"assign|owner|who is working", {"roles": ["owner"]}),
    (r"payout", {"roles": ["payout_id"]}),
    (r"due date|overdue|dso", {"roles": ["due_date"]}),
    (r"trend|prior (month|period)|month[- ]over[- ]month|vs\.? last|history", {"periods": 2}),
]


@dataclass
class WantCheck:
    text: str
    supported: bool
    reason: str


@dataclass
class BriefAnalysis:
    title: str
    audience: str
    primary_decision: str
    profile: str
    profile_scores: dict[str, int]
    profile_cues: dict[str, list[str]]
    display: dict[str, Any]
    wants: list[WantCheck]
    metric_definitions: list[dict[str, str]]
    dimensions: dict[str, int]
    missing_fields: list[str]
    data_issues: list[str]
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def unsupported(self) -> list[WantCheck]:
        return [w for w in self.wants if not w.supported]


def load_brief(path: Path) -> dict[str, Any]:
    raw: dict[str, Any] = yaml.safe_load(path.read_text())
    for key in ("audience", "primary_decision"):
        if not raw.get(key):
            raise ValueError(f"brief {path} is missing required field '{key}'")
    return raw


def _cues(text: str, words: list[str]) -> list[str]:
    return [w for w in words if re.search(r"\b" + re.escape(w), text)]


def analyse(raw: dict[str, Any], vd: VerifiedData) -> BriefAnalysis:
    # Audience cues weigh double: who reads the dashboard matters more than wording.
    aud = str(raw.get("audience", "")).lower()
    rest = " ".join(str(raw.get(k, "")) for k in ("primary_decision", "context")).lower()
    cues = {p: sorted(set(_cues(aud, w)) | set(_cues(rest, w))) for p, w in PROFILES.items()}
    scores = {p: 2 * len(_cues(aud, w)) + len(_cues(rest, w)) for p, w in PROFILES.items()}
    profile = max(scores, key=lambda p: (scores[p], p == "operator"))

    wants: list[WantCheck] = []
    for want in raw.get("wants", []) or []:
        text = str(want)
        needs_roles: set[str] = set()
        needs_periods = 1
        for pattern, need in WANT_RULES:
            if re.search(pattern, text.lower()):
                needs_roles.update(need.get("roles", []))
                needs_periods = max(needs_periods, need.get("periods", 1))
        missing = sorted(r for r in needs_roles if r not in vd.available_roles)
        if missing:
            wants.append(WantCheck(text, False, f"no field for {', '.join(missing)} in the data"))
        elif needs_periods > vd.periods:
            wants.append(WantCheck(
                text, False, f"needs {needs_periods}+ close periods; data has {vd.periods}"))
        else:
            wants.append(WantCheck(text, True, "fields present: " + (", ".join(sorted(needs_roles)) or "n/a")))

    display = {"width": 1200, "height": 820, "medium": "desktop"} | (raw.get("display") or {})
    return BriefAnalysis(
        title=str(raw.get("title", "Dashboard")),
        audience=str(raw["audience"]),
        primary_decision=str(raw["primary_decision"]),
        profile=profile,
        profile_scores=scores,
        profile_cues=cues,
        display=display,
        wants=wants,
        metric_definitions=[
            {"key": m.key, "label": m.label, "unit": m.unit, "provenance": m.provenance, "note": m.note}
            for m in vd.metrics.values()
        ],
        dimensions={k: len(v) for k, v in vd.dimensions.items()},
        missing_fields=vd.missing_roles,
        data_issues=vd.issues,
        raw=raw,
    )
