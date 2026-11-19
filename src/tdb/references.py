"""Reference library: add, process (with a content-addressed cache), and retrieve.

Library entries are human/agent-annotated design notes (YAML). Processing normalises each
entry and extracts what can be read locally (screenshot size, workbook structure). Results
are cached by a hash of the entry + file bytes + extractor version, so unchanged
references are never re-processed. Nothing here sends user data anywhere.
"""

from __future__ import annotations

import hashlib
import json
import re
import struct
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from . import paths, workbook
from .brief import BriefAnalysis
from .designs import Design

EXTRACTOR_VERSION = "3"
NOTE_FIELDS = ["source_url", "creator", "audience", "decision", "focal_point", "layout", "chart_choices",
               "color_semantics", "interaction_pattern", "useful_because", "fits_poorly_when"]
STOPWORDS = {"which", "what", "first", "every", "today", "still", "they", "their", "with", "from", "that",
             "this", "where", "when", "does", "should", "next", "and", "the", "who", "why", "are"}
PROFILE_TAGS = {"operator": {"analyst", "operations", "action-queue"}, "executive": {"executive", "summary"},
                "diagnostic": {"diagnostics", "matrix"}}


def load_library(path: Path | None = None) -> list[dict[str, Any]]:
    p = path or paths.library_file()
    if not p.exists():
        return []
    data = yaml.safe_load(p.read_text()) or {}
    entries: list[dict[str, Any]] = data.get("references", [])
    return entries


def save_library(entries: list[dict[str, Any]], path: Path | None = None) -> None:
    p = path or paths.library_file()
    header = ("# Reference library. `inspected: true` means the page/file was actually read.\n"
              "# These are PATTERN references: layouts for your data are always original.\n")
    p.write_text(header + yaml.safe_dump({"references": entries}, sort_keys=False, allow_unicode=True,
                                         width=100))


def add_entry(kind: str, location: str, meta: dict[str, Any], fetch_title: bool = True) -> dict[str, Any]:
    """Add a URL, local screenshot, or owned workbook. Returns the new entry."""
    entries = load_library()
    slug = re.sub(r"[^a-z0-9]+", "-", (meta.get("title") or Path(location).stem or location).lower()).strip("-")
    entry: dict[str, Any] = {"id": meta.pop("id", None) or slug[:48], "kind": kind}
    if kind == "url":
        entry["source_url"] = location
        if fetch_title and not meta.get("title"):
            entry["title"] = _fetch_title(location)
    elif kind == "screenshot":
        entry["image_path"] = str(paths.resolve(location, Path.cwd()))
    elif kind == "workbook":
        entry["workbook_path"] = str(paths.resolve(location, Path.cwd()))
        entry.setdefault("terms", "owned by the user")
    entry.update(meta)
    entry.setdefault("inspected", kind != "url")
    entry.setdefault("inspection_note", "added locally; annotate design fields with `tdb ref annotate`")
    if any(e["id"] == entry["id"] for e in entries):
        raise ValueError(f"reference id '{entry['id']}' already exists")
    entries.append(entry)
    save_library(entries)
    return entry


def _fetch_title(url: str) -> str:
    """Public page title only (no user data is sent). Failure is non-fatal."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "tableau-design-builder/0.1"})
        with urllib.request.urlopen(req, timeout=8) as r:
            html = r.read(200_000).decode("utf-8", "replace")
        m = re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
        return m.group(1).strip() if m else url
    except Exception:
        return url


def _png_size(path: Path) -> tuple[int, int] | None:
    head = path.read_bytes()[:32]
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        w, h = struct.unpack(">II", head[16:24])
        return int(w), int(h)
    return None


def _cache_key(entry: dict[str, Any]) -> str:
    h = hashlib.sha256(EXTRACTOR_VERSION.encode())
    h.update(json.dumps(entry, sort_keys=True, default=str).encode())
    for k in ("image_path", "workbook_path"):
        if entry.get(k) and paths.resolve(entry[k]).exists():
            h.update(paths.resolve(entry[k]).read_bytes())
    return h.hexdigest()[:20]


def _extract(entry: dict[str, Any]) -> dict[str, Any]:
    notes = {k: entry.get(k) for k in ["id", "kind", "title", "source_type", "tags", "terms",
                                       "inspected", "inspection_note", "tableau_public_url",
                                       "image_url", *NOTE_FIELDS]}
    notes["tags"] = [t.lower() for t in entry.get("tags", [])]
    text = " ".join(str(entry.get(k, "")) for k in NOTE_FIELDS + ["title"]).lower()
    notes["tokens"] = sorted(set(re.findall(r"[a-z][a-z-]{3,}", text)))
    extracted: dict[str, Any] = {}
    if entry.get("image_path"):
        p = paths.resolve(entry["image_path"])
        extracted["image"] = {"exists": p.exists(), "size_px": _png_size(p) if p.exists() else None}
    if entry.get("workbook_path"):
        p = paths.resolve(entry["workbook_path"])
        if p.exists():
            info = workbook.parse(p)
            extracted["workbook"] = {
                "version": info.version,
                "sheets": [{"name": s.name, "mark": s.mark} for s in info.sheets],
                "dashboards": {k: list(v) for k, v in info.dashboards.items()},
                "zones": {k: len(v) for k, v in info.zones.items()},
                "calculations": len(info.calcs),
            }
        else:
            extracted["workbook"] = {"exists": False}
    notes["extracted"] = extracted
    return notes


@dataclass
class ProcessResult:
    notes: list[dict[str, Any]]
    hits: int
    misses: int
    seconds: float


def process_all(entries: list[dict[str, Any]] | None = None, cache: Path | None = None) -> ProcessResult:
    entries = entries if entries is not None else load_library()
    cache = cache or paths.cache_dir()
    cache.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    notes, hits, misses = [], 0, 0
    for e in entries:
        f = cache / f"{e['id']}-{_cache_key(e)}.json"
        if f.exists():
            notes.append(json.loads(f.read_text()))
            hits += 1
            continue
        n = _extract(e)
        f.write_text(json.dumps(n, indent=1))
        notes.append(n)
        misses += 1
    return ProcessResult(notes, hits, misses, time.perf_counter() - t0)


def retrieve(notes: list[dict[str, Any]], design: Design, ba: BriefAnalysis, k: int = 2) -> list[dict[str, Any]]:
    """Best-matching references for one design, each with the reasons it was chosen."""
    brief_tokens = set(re.findall(r"[a-z][a-z-]{3,}", (ba.primary_decision + " " + ba.audience).lower())) - STOPWORDS
    scored = []
    for n in notes:
        if not n.get("inspected"):
            continue  # never ground a design on something nobody actually looked at
        tags = set(n.get("tags", []))
        shared = sorted(tags & set(design.tags))
        prof = sorted(tags & PROFILE_TAGS.get(design.serves, set()))
        words = sorted(brief_tokens & set(n.get("tokens", [])))[:4]
        score = 2 * len(shared) + 2 * len(prof) + 0.5 * len(words)
        if score <= 0:
            continue
        reasons = []
        if shared:
            reasons.append("pattern tags: " + ", ".join(shared))
        if prof:
            reasons.append(f"same audience type ({design.serves})")
        if words:
            reasons.append("brief words: " + ", ".join(words))
        scored.append({"id": n["id"], "title": n.get("title"), "creator": n.get("creator"),
                       "source_url": n.get("source_url") or n.get("tableau_public_url"),
                       "score": round(score, 1), "reasons": reasons,
                       "useful_because": n.get("useful_because"), "fits_poorly_when": n.get("fits_poorly_when")})
    scored.sort(key=lambda s: (-float(s["score"]), str(s["id"])))
    return scored[:k]
