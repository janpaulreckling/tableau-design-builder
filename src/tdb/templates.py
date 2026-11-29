"""Template library: match a dataset to the best-fitting .twb blueprint in /templates.

Matching reads the item CSV's header (the "detected columns"). A template qualifies only if every
required column is present; ties go to the template covering more optional columns. An explicit
template name overrides the ranking but must still qualify, so a mismatched dataset fails loudly
instead of producing a workbook with broken fields.
"""

from __future__ import annotations

import csv
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml

from . import paths

TEMPLATES_DIR = paths.ROOT / "templates"
MANIFEST = TEMPLATES_DIR / "templates.yaml"


class TemplateError(ValueError):
    pass


@dataclass
class Match:
    name: str
    path: str
    dashboard: str
    data_file: str
    use_case: str
    chosen_by: str  # "auto" | "override"
    matched_required: list[str]
    matched_optional: list[str]
    reasons: list[str]
    warnings: list[str] = field(default_factory=list)
    ranking: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def load_manifest(manifest: Path = MANIFEST) -> dict[str, dict[str, Any]]:
    data = yaml.safe_load(manifest.read_text()) or {}
    out: dict[str, dict[str, Any]] = data.get("templates") or {}
    return out


def contract_path(name: str, manifest: Path = MANIFEST) -> Path:
    """The dataset contract (roles, labels, metrics) a template reads its data through."""
    spec = load_manifest(manifest).get(name)
    if spec is None:
        raise TemplateError(f"unknown template '{name}'")
    return paths.ROOT / "datasets" / str(spec.get("contract", "cash_recon.yaml"))


def _read_csv(csv_path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with csv_path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
        return [h.strip() for h in (reader.fieldnames or [])], rows


def _score(name: str, spec: dict[str, Any], header: set[str], filled: set[str]) -> dict[str, Any]:
    req, opt = list(spec.get("required", [])), list(spec.get("optional", []))
    return {"name": name, "missing_required": [c for c in req if c not in header],
            "matched_required": [c for c in req if c in header],
            "empty_required": [c for c in req if c in header and c not in filled],
            "matched_optional": [c for c in opt if c in header], "optional_total": len(opt)}


def match(csv_path: Path, override: str | None = None, manifest: Path = MANIFEST) -> Match:
    specs = load_manifest(manifest)
    if not specs:
        raise TemplateError(f"no templates in {manifest}")
    if override and override not in specs:
        raise TemplateError(f"unknown template '{override}'; available: {', '.join(sorted(specs))}")
    header_list, rows = _read_csv(csv_path)
    header = set(header_list)
    filled = {h for h in header if any((r.get(h) or "").strip() for r in rows)}
    scores = [_score(n, s, header, filled) for n, s in specs.items()]
    # a template whose required columns exist but hold no value (empty extra columns in an export) ranks after one
    # whose required columns carry data; it still qualifies when nothing else does
    ranking = sorted(scores, key=lambda s: (len(s["missing_required"]), len(s["empty_required"]),
                                            -len(s["matched_optional"]), s["name"]))

    if override:
        pick = next(s for s in scores if s["name"] == override)
        if pick["missing_required"]:
            raise TemplateError(f"template '{override}' needs columns missing from {csv_path.name}: "
                                f"{', '.join(pick['missing_required'])}")
        chosen_by = "override"
    else:
        pick = ranking[0]
        if pick["missing_required"]:
            detail = "; ".join(f"{s['name']} lacks {', '.join(s['missing_required'])}" for s in ranking)
            raise TemplateError(f"no template fits {csv_path.name} ({detail})")
        chosen_by = "auto"

    spec = specs[pick["name"]]
    reasons = [f"all {len(pick['matched_required'])} required columns present "
               f"({', '.join(pick['matched_required'])})",
               f"{len(pick['matched_optional'])}/{pick['optional_total']} optional columns present"]
    if chosen_by == "override":
        reasons.insert(0, "chosen with --template")
    warnings = []
    for col, expected in (spec.get("expected_values") or {}).items():
        seen = {r.get(col, "") for r in rows}
        absent = [v for v in expected if v not in seen]
        if len(absent) == len(expected):
            warnings.append(f"column '{col}' has none of the values the template compares against "
                            f"({', '.join(expected)}); its charts would be empty")
        elif absent:
            warnings.append(f"column '{col}' never contains {', '.join(absent)}; those series will be empty")
    for col, known in (spec.get("known_values") or {}).items():
        unknown = sorted({r.get(col, "") for r in rows} - set(known) - {""})
        if unknown:
            warnings.append(f"column '{col}' has values the template does not style ({', '.join(unknown)}); "
                            "they will appear in Tableau's default colours")
    return Match(name=pick["name"], path=str(manifest.parent / spec["file"]), dashboard=spec["dashboard"],
                 data_file=spec.get("data_file", csv_path.name), use_case=spec.get("use_case", ""),
                 chosen_by=chosen_by, matched_required=pick["matched_required"],
                 matched_optional=pick["matched_optional"], reasons=reasons, warnings=warnings, ranking=ranking)
