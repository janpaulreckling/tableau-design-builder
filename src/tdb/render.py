"""Render HTML previews (one per design) and the comparison page.

Self-contained HTML: inline CSS/SVG/JS, no external requests, so input data stays local.
Every displayed number comes from VerifiedData and is tagged with data-metric so the
previews can be reconciled against each other automatically.
"""

from __future__ import annotations

import html
import json
from collections import defaultdict
from typing import Any

from . import data as D
from .brief import BriefAnalysis
from .designs import Design, Recommendation, View

STATUS_COLOR = {"Auto-matched": "var(--good)", "Matched, needs review": "var(--warning)", "Review": "var(--warning)",
                "Unmatched": "var(--serious)"}
STATUS_ICON = {"Auto-matched": "✓", "Matched, needs review": "!", "Review": "!", "Unmatched": "×"}
SEV_COLOR = {"critical": "var(--critical)", "serious": "var(--serious)", "warning": "var(--warning)"}
SEQ = ["#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#256abf", "#184f95", "#0d366b"]

CSS = """
:root{color-scheme:light;--bg:#f4f3ef;--surface:#fcfcfb;--ink:#0b0b0b;--ink2:#52514e;--muted:#8a8984;
--rule:#e4e2dc;--series:#2a78d6;--seriesSoft:#cde2fb;--good:#0ca30c;--warning:#fab219;--serious:#ec835a;
--critical:#d03b3b;--accent:#2a78d6}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){color-scheme:dark;--bg:#111110;
--surface:#1a1a19;--ink:#f0efec;--ink2:#c3c2b7;--muted:#8f8e86;--rule:#2e2e2b;--series:#3987e5;
--seriesSoft:#1c3a5e;--accent:#3987e5}}
:root[data-theme="dark"]{color-scheme:dark;--bg:#111110;--surface:#1a1a19;--ink:#f0efec;--ink2:#c3c2b7;
--muted:#8f8e86;--rule:#2e2e2b;--series:#3987e5;--seriesSoft:#1c3a5e;--accent:#3987e5}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);
font:13px/1.35 -apple-system,BlinkMacSystemFont,"Segoe UI",system-ui,sans-serif}
.wrap{max-width:1232px;margin:0 auto;padding:16px}
.label{display:inline-block;font:600 11px/1 ui-monospace,Menlo,monospace;letter-spacing:.04em;
padding:5px 8px;border-radius:4px;border:1px solid var(--rule);background:var(--surface);color:var(--ink2);margin-right:6px}
.label.warn{border-color:var(--critical);color:var(--critical)}
.canvas{position:relative;width:100%;aspect-ratio:1200/820;background:var(--surface);border:1px solid var(--rule);
border-radius:6px;margin-top:10px;overflow:hidden}
.zone{position:absolute;padding:10px 14px;overflow:auto;border-top:1px solid var(--rule)}
.zone.first{border-top:0}
.zone h3{margin:0 0 6px;font-size:12px;font-weight:600;color:var(--ink2);text-transform:none}
.zone .ord{font:600 10px ui-monospace,monospace;color:var(--muted);margin-right:6px}
.hdr{position:absolute;left:0;top:0;width:100%;height:6.83%;padding:10px 14px;display:flex;
align-items:baseline;gap:12px;border-bottom:1px solid var(--rule)}
.hdr h1{font-size:17px;margin:0}.hdr .q{color:var(--ink2)}
.kpis{display:flex;gap:28px;align-items:flex-end;height:100%}
.kpi .v{font-size:24px;font-weight:650;font-variant-numeric:tabular-nums;line-height:1.1}
.kpi .l{color:var(--ink2);font-size:12px}.kpi .p{color:var(--muted);font-size:10px}
.kpi.small .v{font-size:17px}
.kpis.strip{align-items:center;flex-wrap:wrap;gap:22px}.tiers{font-size:12px;color:var(--ink2)}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
th{font-weight:600;color:var(--ink2);text-align:left;border-bottom:1px solid var(--rule);padding:4px 6px;
position:sticky;top:0;background:var(--surface)}
td{padding:3px 6px;border-bottom:1px solid var(--rule)}td.n,th.n{text-align:right}
tr.hidden{display:none}tr.hl td{background:var(--seriesSoft)}tr.dim td{opacity:.35}
.chip{display:inline-flex;align-items:center;gap:4px;font-size:12px}
.dot{width:9px;height:9px;border-radius:2px;display:inline-block}
svg text{fill:var(--ink2);font-size:11px}svg .val{fill:var(--ink);font-weight:600}
.bar{cursor:pointer}.bar:hover rect.m{opacity:.8}.bar.sel rect.m{stroke:var(--ink);stroke-width:2}
.cell{cursor:pointer}.cell.sel rect{stroke:var(--ink);stroke-width:2.5}
.headline{font-size:17px;line-height:1.35;max-width:1050px}.headline b{font-weight:650}
.note{color:var(--muted);font-size:11px}
.filterbar{font-size:11px;color:var(--ink2);margin-bottom:4px;min-height:14px}
.filterbar button{font:inherit;border:1px solid var(--rule);background:var(--surface);color:var(--ink);
border-radius:4px;padding:1px 6px;cursor:pointer}
.legend{display:flex;gap:14px;margin:4px 0 8px;flex-wrap:wrap}
.meta{margin-top:14px;display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px}
.card{background:var(--surface);border:1px solid var(--rule);border-radius:6px;padding:12px}
.card h2{font-size:13px;margin:0 0 6px}.card ul{margin:0;padding-left:18px}
a{color:var(--accent)}
td.ref{font:12px ui-monospace,Menlo,monospace;color:var(--ink2)}
#ctx td{padding:2px 6px}
.tip{position:fixed;pointer-events:none;z-index:10;background:var(--ink);color:var(--surface);padding:6px 9px;
border-radius:5px;font-size:12px;line-height:1.4;white-space:pre-line;max-width:300px;opacity:0}
@media (max-width:760px){.canvas{aspect-ratio:auto;height:auto}.zone,.hdr{position:static;width:auto!important;
height:auto!important}}
"""


def esc(x: Any) -> str:
    return html.escape(str(x))


def num(vd: D.VerifiedData, key: str) -> str:
    m = vd.metrics[key]
    if m.provenance == "derived+reconciled":
        how = f"Recomputed from {len(vd.items)} item rows&#10;Matches the pipeline summary ({esc(m.note.split()[1])})"
    elif m.provenance == "source-reported":
        how = "Reported by the pipeline summary&#10;Not re-derivable from item rows"
    else:
        how = f"{esc(m.provenance)}&#10;{esc(m.note)}" if m.note else f"Recomputed from {len(vd.items)} item rows"
    return (f'<span class="num" data-metric="{key}" data-value="{m.value}" title="{esc(m.label)}&#10;{how}">'
            f'{D.fmt(m)}</span>')


def kpi(vd: D.VerifiedData, key: str, small: bool = False) -> str:
    m = vd.metrics[key]
    prov = "reported by pipeline" if m.provenance == "source-reported" else "recomputed from items"
    return (f'<div class="kpi{" small" if small else ""}"><div class="v">{num(vd, key)}</div>'
            f'<div class="l">{esc(m.label)}</div><div class="p">{prov}</div></div>')


def hbars(rows: list[tuple[str, float, str]], filter_role: str | None = None, color: str = "var(--series)",
          width: int = 470, colors: dict[str, str] | None = None, tips: list[str] | None = None) -> str:
    """Ranked horizontal bars, single series, direct value labels. rows = (label, value, display)."""
    if not rows:
        return '<p class="note">No rows.</p>'
    lab_w, bar_h, gap = 150, 15, 6
    vmax = max(v for _, v, _ in rows) or 1
    plot = width - lab_w - 90
    h = len(rows) * (bar_h + gap)
    out = [f'<svg viewBox="0 0 {width} {h}" width="100%" role="img">']
    for i, (label, v, disp) in enumerate(rows):
        y = i * (bar_h + gap)
        bw = max(2, plot * v / vmax)
        fill = (colors or {}).get(label, color)
        attr = f' data-role="{filter_role}" data-value="{esc(label)}"' if filter_role else ""
        out.append(
            f'<g class="bar"{attr}><title>{esc(tips[i] if tips else f"{label}: {disp}")}</title>'
            f'<rect x="0" y="{y}" width="{width}" height="{bar_h + gap}" fill="transparent"/>'
            f'<text x="{lab_w - 8}" y="{y + 11}" text-anchor="end">{esc(label)[:24]}</text>'
            f'<rect class="m" x="{lab_w}" y="{y}" width="{bw:.1f}" height="{bar_h}" rx="3" fill="{fill}"/>'
            f'<text class="val" x="{lab_w + bw + 6:.1f}" y="{y + 11}">{esc(disp)}</text></g>')
    out.append("</svg>")
    return "".join(out)


def vbars(rows: list[tuple[str, float, str]], filter_role: str, width: int = 470, height: int = 190,
          tips: list[str] | None = None) -> str:
    vmax = max((v for _, v, _ in rows), default=1) or 1
    n = len(rows)
    slot = width / max(n, 1)
    bw = min(70, slot * 0.6)
    base = height - 22
    out = [f'<svg viewBox="0 0 {width} {height}" width="100%" role="img">',
           f'<line x1="0" x2="{width}" y1="{base}" y2="{base}" stroke="var(--rule)"/>']
    for i, (label, v, disp) in enumerate(rows):
        x = i * slot + (slot - bw) / 2
        bh = max(2, (base - 22) * v / vmax)
        out.append(
            f'<g class="bar" data-role="{filter_role}" data-value="{esc(label)}"><title>{esc(tips[i] if tips else f"{label}: {disp}")}</title>'
            f'<rect x="{i * slot}" y="0" width="{slot}" height="{height}" fill="transparent"/>'
            f'<rect class="m" x="{x:.1f}" y="{base - bh:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="3" fill="var(--series)"/>'
            f'<text class="val" x="{x + bw / 2:.1f}" y="{base - bh - 5:.1f}" text-anchor="middle">{esc(disp)}</text>'
            f'<text x="{x + bw / 2:.1f}" y="{height - 6}" text-anchor="middle">{esc(label)}</text></g>')
    out.append("</svg>")
    return "".join(out)


def short_status(s: str) -> str:
    return "Review" if s == "Matched, needs review" else s


def status_chip(s: str) -> str:
    return (f'<span class="chip"><span class="dot" style="background:{STATUS_COLOR.get(s, "var(--muted)")}"></span>'
            f'{STATUS_ICON.get(s, "")} {esc(s)}</span>')


def sev_chip(s: str) -> str:
    return (f'<span class="chip"><span class="dot" style="background:{SEV_COLOR.get(s, "var(--muted)")}"></span>'
            f'{esc(s or "-")}</span>') if s else "-"


# --------------------------------------------------------------------------- views

class Ctx:
    def __init__(self, vd: D.VerifiedData, ba: BriefAnalysis) -> None:
        self.vd, self.ba = vd, ba
        self.checks: dict[str, float] = {}


def v_kpi_band(c: Ctx, v: View) -> str:
    keys = [k.strip() for k in v.fields["metrics"].split(",")]
    return '<div class="kpis">' + "".join(kpi(c.vd, k) for k in keys) + "</div>"


def v_kpi_strip(c: Ctx, v: View) -> str:
    vd = c.vd
    tiers = D.group_sum(vd, vd.items, "tier")
    parts = " · ".join(f"{esc(t)}: {n}" for t, n, _ in tiers)
    return ('<div class="kpis strip">' + kpi(vd, "auto_match_rate", True) + kpi(vd, "auto_matched", True)
            + kpi(vd, "cash_items", True) + f'<div class="kpi small"><div class="l">Payments by tier</div>'
            f'<div class="tiers">{parts}</div></div></div>')


def v_queue(c: Ctx, v: View, limit: int | None = None) -> str:
    vd = c.vd
    r = vd.roles
    rows = D.queue(vd)
    c.checks[f"{v.id}:sum_amount"] = round(sum(vd.amount(x) for x in rows), 2)
    body = []
    for x in rows[:limit] if limit else rows:
        body.append(
            f'<tr data-exception="{esc(x[r["exception"]])}" data-aging="{esc(x[r["aging"]])}" '
            f'title="{esc(x[r["source"]])} · {esc(x[r["id"]])}&#10;Cash date {esc(x[r["date"]])} · {esc(x[r["aging"]])}">'
            f'<td>{sev_chip(x[r["severity"]])}</td><td>{status_chip(short_status(x[r["status"]]))}</td>'
            f'<td>{esc(x[r["exception"]])}</td><td>{esc(x[r["customer"]] or "Unknown payer")}</td>'
            f'<td class="ref">…{esc(x[r["id"]][-6:])}</td><td class="n">{esc(x[r["age_days"]])}d</td>'
            f'<td class="n">{D.fmt_value(vd.amount(x), "usd")}</td></tr>')
    return ('<div class="filterbar" id="fb"></div><table id="queue"><thead><tr><th>Severity</th><th>Status</th>'
            '<th>Reason</th><th>Customer</th><th>Ref</th><th class="n">Age</th><th class="n">Amount</th></tr></thead><tbody>'
            + "".join(body) + "</tbody></table>")


def v_top_open(c: Ctx, v: View) -> str:
    vd = c.vd
    r = vd.roles
    rows = sorted(vd.review_rows(), key=lambda x: -vd.amount(x))[:5]
    c.checks[f"{v.id}:top5_amount"] = round(sum(vd.amount(x) for x in rows), 2)
    share = c.checks[f"{v.id}:top5_amount"] / vd.metrics["review_usd"].value if vd.metrics["review_usd"].value else 0
    body = "".join(
        f'<tr><td>{esc(x[r["customer"]] or "(no payer name)")}</td><td>{status_chip(x[r["status"]])}</td>'
        f'<td>{esc(x[r["exception"]])}</td><td class="n">{D.fmt_value(vd.amount(x), "usd")}</td>'
        f'<td class="n">{esc(x[r["age_days"]])}d</td></tr>' for x in rows)
    return (f'<p class="note">These five items are {share * 100:.0f}% of the {num(vd, "review_usd")} awaiting review.</p>'
            '<table><thead><tr><th>Customer</th><th>Status</th><th>Reason</th><th class="n">Amount</th>'
            '<th class="n">Age</th></tr></thead><tbody>' + body + "</tbody></table>")


def v_by_reason(c: Ctx, v: View) -> str:
    vd = c.vd
    g = sorted(D.group_sum(vd, vd.review_rows(), "exception"), key=lambda t: -t[2])
    c.checks[f"{v.id}:sum_amount"] = round(sum(a for _, _, a in g), 2)
    tips = [f"{k}\n{D.fmt_value(a, 'usd')} awaiting review\n{n} payment{'s' if n != 1 else ''}\nClick to filter the queue"
            for k, n, a in g]
    return hbars([(k or "(none)", a, f"{D.fmt_value(a, 'usd')} ({n})") for k, n, a in g], "exception", tips=tips)


def v_by_aging(c: Ctx, v: View) -> str:
    vd = c.vd
    g = D.group_sum(vd, vd.review_rows(), "aging")
    c.checks[f"{v.id}:sum_amount"] = round(sum(a for _, _, a in g), 2)
    tips = [f"Waiting {k}\n{D.fmt_value(a, 'usd')} awaiting review\n{n} payment{'s' if n != 1 else ''}\nClick to filter the queue"
            for k, n, a in g]
    return vbars([(k, a, f"{D.fmt_value(a, 'usd')} ({n})") for k, n, a in g], "aging", tips=tips)


def v_headline(c: Ctx, v: View) -> str:
    vd = c.vd
    m = vd.metrics
    auto_cash = round(sum(vd.amount(x) for x in vd.items if x[vd.roles["status"]] == vd.config["auto_status"]), 2)
    share = auto_cash / m["cash_usd"].value if m["cash_usd"].value else 0
    verdict = "Not ready to sign off" if m["review_items"].value else "Ready to sign off"
    return (f'<div class="headline"><b>{verdict}:</b> {num(vd, "auto_matched")} of {num(vd, "cash_items")} '
            f'payments ({share * 100:.0f}% of cash) matched automatically; {num(vd, "review_usd")} across '
            f'{num(vd, "review_items")} payments still needs a decision.</div>')


def v_status_split(c: Ctx, v: View) -> str:
    vd = c.vd
    g = D.group_sum(vd, vd.items, "status")
    tot_amt = sum(a for _, _, a in g) or 1
    tot_n = sum(n for _, n, _ in g) or 1
    c.checks[f"{v.id}:sum_amount"] = round(tot_amt, 2)
    c.checks[f"{v.id}:count"] = tot_n
    width, bh = 1150, 34
    out = ['<div class="legend">' + "".join(status_chip(s) for s, _, _ in g) + "</div>",
           f'<svg viewBox="0 0 {width} 120" width="100%" role="img">']
    for row, (label, total, idx) in enumerate([("Share of cash", tot_amt, 2), ("Share of payments", tot_n, 1)]):
        y = 10 + row * 56
        out.append(f'<text x="0" y="{y - 2}">{label}</text>')
        x = 0.0
        for s, n, a in g:
            val = (n, a)[idx - 1]
            w = (width - 4) * val / total
            disp = D.fmt_value(a, "usd") if idx == 2 else f"{n}"
            out.append(f'<g><title>{esc(s)}&#10;{n} payments · {D.fmt_value(a, "usd")}&#10;{val / total * 100:.1f}% of {"cash" if idx == 2 else "payments"}</title>'
                       f'<rect x="{x:.1f}" y="{y + 4}" width="{max(w - 2, 1):.1f}" height="{bh}" rx="3" '
                       f'fill="{STATUS_COLOR.get(s, "var(--muted)")}"/>')
            short = f"{val / total * 100:.0f}%"
            text = f"{short} · {disp}" if w > 9 * len(f"{short} · {disp}") else short if w > 40 else ""
            if text:
                out.append(f'<text class="val" x="{x + 8:.1f}" y="{y + 26}" style="fill:#0b0b0b">{text}</text>')
            out.append("</g>")
            x += w
    out.append("</svg>")
    return "".join(out)


def v_footnote(c: Ctx, v: View) -> str:
    vd = c.vd
    rep = [m.label for m in vd.metrics.values() if m.provenance == "source-reported"]
    flags = "; ".join(f"{w.text} - {w.reason}" for w in c.ba.unsupported)
    return (f'<p class="note">Recomputed from {len(vd.items)} item rows and reconciled to the pipeline summary: '
            f'payments, cash, auto-match, review cash, exceptions. Reported by the pipeline (not re-derivable): '
            f'{esc(", ".join(rep))}.' + (f' Not shown (data missing): {len(c.ba.unsupported)} brief ask(s), see below.' if flags else "") + "</p>")


def v_matrix(c: Ctx, v: View) -> str:
    vd = c.vd
    tiers = vd.dimensions["tier"]
    statuses = vd.dimensions["status"]
    mtx = D.matrix(vd, "tier", "status")
    c.checks[f"{v.id}:count"] = sum(n for n, _ in mtx.values())
    c.checks[f"{v.id}:sum_amount"] = round(sum(a for _, a in mtx.values()), 2)
    nmax = max((n for n, _ in mtx.values()), default=1)
    lab_w, cw, ch = 160, 180, 74
    width, height = lab_w + cw * len(statuses), 30 + ch * len(tiers)
    out = [f'<svg viewBox="0 0 {width} {height}" width="100%" role="img">']
    for j, s in enumerate(statuses):
        out.append(f'<text x="{lab_w + j * cw + cw / 2}" y="16" text-anchor="middle">{STATUS_ICON.get(s, "")} {esc(s)}</text>')
    for i, t in enumerate(tiers):
        y = 26 + i * ch
        out.append(f'<text x="{lab_w - 10}" y="{y + ch / 2 + 4}" text-anchor="end">{esc(t)}</text>')
        for j, s in enumerate(statuses):
            n, a = mtx.get((t, s), (0, 0.0))
            x = lab_w + j * cw
            step = 0 if n == 0 else min(len(SEQ) - 1, 1 + round((len(SEQ) - 2) * n / nmax))
            fill = "var(--bg)" if n == 0 else SEQ[step]
            ink = "#0b0b0b" if step < 4 else "#ffffff"
            tip = (f'{n} payment{"s" if n != 1 else ""} · {D.fmt_value(a, "usd")}&#10;Click to highlight its reasons'
                   if n else "No payments")
            cls = ' class="cell"' if n else ""
            out.append(f'<g{cls} data-tier="{esc(t)}" data-status="{esc(s)}"><title>{esc(t)} × {esc(s)}&#10;'
                       f'{tip}</title><rect x="{x + 2}" y="{y + 2}" width="{cw - 4}" '
                       f'height="{ch - 4}" rx="4" fill="{fill}"/>')
            if n:
                out.append(f'<text x="{x + cw / 2}" y="{y + ch / 2 - 2}" text-anchor="middle" style="fill:{ink};'
                           f'font-size:20px;font-weight:650">{n}</text><text x="{x + cw / 2}" y="{y + ch / 2 + 16}" '
                           f'text-anchor="middle" style="fill:{ink}">{D.fmt_value(a, "usd")}</text>')
            out.append("</g>")
    out.append("</svg>")
    return (out[0] + "".join(out[1:]) +
            '<p class="note">Colour = number of payments (light → dark). Click a cell to highlight its reasons below.</p>')


def v_tier_rate(c: Ctx, v: View) -> str:
    vd = c.vd
    r = vd.roles
    rows, tips = [], []
    for t, n, _ in D.group_sum(vd, vd.items, "tier"):
        auto = sum(1 for x in vd.items if x[r["tier"]] == t and x[r["status"]] == vd.config["auto_status"])
        rows.append((t, auto / n if n else 0.0, f"{auto}/{n} auto"))
        tips.append(f"{t}\n{auto} of {n} payments auto-matched ({(auto / n if n else 0) * 100:.0f}%)\n{n - auto} left for review")
    return (hbars(rows, None, width=420, tips=tips) +
            f'<p class="note">Overall: {num(vd, "auto_matched")} of {num(vd, "cash_items")} auto-matched '
            f'({num(vd, "auto_match_rate")}).</p>')


def v_exc_by_tier(c: Ctx, v: View) -> str:
    vd = c.vd
    r = vd.roles
    tiers = vd.dimensions["tier"]
    counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    combos: dict[str, set[str]] = defaultdict(set)
    for x in vd.items:
        if not x[r["exception"]]:
            continue
        counts[x[r["exception"]]][x[r["tier"]]] += 1
        combos[x[r["exception"]]].add(f'{x[r["tier"]]}|{x[r["status"]]}')
    c.checks[f"{v.id}:count"] = sum(sum(d.values()) for d in counts.values())
    head = "".join(f'<th class="n">{esc(t)}</th>' for t in tiers)
    body = "".join(
        f'<tr data-combos="{esc(";".join(sorted(combos[e])))}"><td>{esc(e)}</td>'
        + "".join(f'<td class="n">{counts[e][t] or ""}</td>' for t in tiers) + "</tr>"
        for e in sorted(counts, key=lambda e: -sum(counts[e].values())))
    return (f'<table id="ctx"><thead><tr><th>Exception reason</th>{head}</tr></thead><tbody>{body}</tbody></table>'
            f'<p class="note">{num(vd, "open_exceptions")} open exceptions in total.</p>')


RENDERERS = {"kpi_review": v_kpi_band, "kpi_close": v_kpi_band, "queue": v_queue, "by_reason": v_by_reason,
             "by_aging": v_by_aging, "match_strip": v_kpi_strip, "headline": v_headline,
             "status_split": v_status_split, "top_open": v_top_open, "footnote": v_footnote, "matrix": v_matrix,
             "tier_rate": v_tier_rate, "exc_by_tier": v_exc_by_tier}

JS_FILTER = """
<script>
(()=>{const sel={};const fb=document.getElementById('fb');
function apply(){document.querySelectorAll('#queue tbody tr').forEach(tr=>{let ok=true;
for(const[k,v]of Object.entries(sel)){if(tr.dataset[k]!==v)ok=false}tr.classList.toggle('hidden',!ok)});
document.querySelectorAll('.bar[data-role]').forEach(g=>g.classList.toggle('sel',sel[g.dataset.role]===g.dataset.value));
const parts=Object.entries(sel).map(([k,v])=>k+' = '+v);
fb.innerHTML=parts.length?'Filtered: '+parts.join(', ')+' <button id="clr">clear</button>':'Click a reason or age bar to filter this queue.';
const b=document.getElementById('clr');if(b)b.onclick=()=>{for(const k in sel)delete sel[k];apply()}}
document.querySelectorAll('.bar[data-role]').forEach(g=>g.addEventListener('click',()=>{const k=g.dataset.role;
sel[k]=sel[k]===g.dataset.value?undefined:g.dataset.value;if(!sel[k])delete sel[k];apply()}));apply()})();
</script>"""

JS_TOOLTIP = """
<script>
(()=>{const tip=document.createElement('div');tip.className='tip';tip.setAttribute('role','tooltip');document.body.appendChild(tip);
document.querySelectorAll('svg title').forEach(t=>{const p=t.parentNode;if(p.tagName!=='svg'){p.dataset.tip=t.textContent;t.remove()}});
document.querySelectorAll('[title]').forEach(e=>{e.dataset.tip=e.getAttribute('title');e.removeAttribute('title')});
document.addEventListener('pointermove',e=>{const el=e.target.closest&&e.target.closest('[data-tip]');
if(!el){tip.style.opacity=0;return}tip.textContent=el.dataset.tip;tip.style.opacity=1;
const r=tip.getBoundingClientRect();let x=e.clientX+14,y=e.clientY+14;
if(x+r.width>innerWidth-8)x=e.clientX-r.width-14;if(y+r.height>innerHeight-8)y=e.clientY-r.height-14;
tip.style.left=x+'px';tip.style.top=y+'px'});document.addEventListener('pointerleave',()=>tip.style.opacity=0)})();
</script>"""

JS_HIGHLIGHT = """
<script>
(()=>{let cur=null;document.querySelectorAll('.cell').forEach(g=>g.addEventListener('click',()=>{
const key=g.dataset.tier+'|'+g.dataset.status;cur=cur===key?null:key;
document.querySelectorAll('.cell').forEach(c=>c.classList.toggle('sel',cur===c.dataset.tier+'|'+c.dataset.status));
document.querySelectorAll('#ctx tbody tr').forEach(tr=>{const hit=cur&&tr.dataset.combos.split(';').includes(cur);
tr.classList.toggle('hl',!!hit);tr.classList.toggle('dim',!!cur&&!hit)})}))})();
</script>"""


def labels(vd: D.VerifiedData) -> str:
    out = '<span class="label">HTML PREVIEW</span><span class="label warn">TABLEAU RENDERING: UNVERIFIED</span>'
    if vd.is_fixture:
        out += '<span class="label warn">DEMO FIXTURE - synthetic data</span>'
    return out


def render_design(d: Design, vd: D.VerifiedData, ba: BriefAnalysis, refs: list[dict[str, Any]],
                  rec: Recommendation) -> tuple[str, dict[str, Any]]:
    c = Ctx(vd, ba)
    zones = []
    for v in d.views:
        x, y, w, h = v.zone
        order = d.reading_order.index(v.id) + 1 if v.id in d.reading_order else "-"
        inner = RENDERERS[v.id](c, v)
        style = f"left:{x / 12:.3f}%;top:{y / 8.2:.3f}%;width:{w / 12:.3f}%;height:{h / 8.2:.3f}%"
        zones.append(f'<section class="zone{" first" if y <= 56 else ""}" data-view="{v.id}" data-kind="{v.kind}" '
                     f'style="{style}"><h3><span class="ord">{order}</span>{esc(v.title)}</h3>{inner}</section>')
    used = sorted({k for k in vd.metrics})
    payload = {"design": d.key, "fingerprint": d.fingerprint(), "dataset_fingerprint": vd.fingerprint,
               "metrics": {k: vd.metrics[k].value for k in used}, "checks": c.checks}
    rec_flag = " (recommended)" if rec.key == d.key else ""
    ref_html = "".join(
        f'<li><a href="{esc(r["source_url"])}">{esc(r["title"])}</a> - {esc(r["creator"])}<br>'
        f'<span class="note">why: {esc("; ".join(r["reasons"]))}</span></li>' for r in refs) or "<li>none matched</li>"
    flags = "".join(f"<li>{esc(w.text)}: <b>{esc(w.reason)}</b></li>" for w in ba.unsupported)
    dropped = "".join(f"<li>{esc(x)}</li>" for x in d.dropped_interactions)
    inter = "".join(f"<li>{esc(i.kind)}: {esc(i.description)}</li>" for i in d.interactions)
    js = JS_FILTER if d.drill_model == "filter-to-list" else JS_HIGHLIGHT if d.drill_model == "cell-highlight-context" else ""
    page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{d.key} · {esc(d.name)}</title>
<style>{CSS}</style></head><body><div class="wrap">
<div>{labels(vd)}<span class="label">Design {d.key}{rec_flag}</span><span class="label">{esc(vd.label)}</span></div>
<div class="canvas" data-design="{d.key}"><div class="hdr"><h1>{esc(d.name)}</h1><span class="q">{esc(d.main_question)}</span></div>
{"".join(zones)}</div>
<div class="meta">
<div class="card"><h2>Structure</h2><ul><li>Serves: {esc(d.audience_label)}</li><li>Notice first: {esc(d.notice_first)}</li>
<li>Dominant view: {esc(d.view(d.dominant).title)} ({esc(d.dominant_kind)})</li>
<li>Drill model: {esc(d.drill_model)} - {esc(d.drill_description)}</li><li>Trade-off: {esc(d.trade_off)}</li>
<li class="note">Canvas 1200×820 px (template size). Numbers in the zone titles give the reading order.</li></ul></div>
<div class="card"><h2>Interactions offered</h2><ul>{inter}</ul>{"<h2>Not offered (data missing)</h2><ul>" + dropped + "</ul>" if dropped else ""}</div>
<div class="card"><h2>Reference patterns</h2><ul>{ref_html}</ul></div>
{"<div class='card'><h2>Brief asks the data cannot answer</h2><ul>" + flags + "</ul></div>" if flags else ""}
</div></div>
<script type="application/json" id="tdb-metrics">{json.dumps(payload)}</script>{js}{JS_TOOLTIP}</body></html>"""
    return page, payload


def render_compare(designs: list[Design], rec: Recommendation, ba: BriefAnalysis, vd: D.VerifiedData,
                   refs: dict[str, list[dict[str, Any]]], distinct: Any, job_id: str) -> str:
    ordered = sorted(designs, key=lambda d: d.key != rec.key)
    rows = []
    for i, d in enumerate(ordered, 1):
        r = "<br>".join(f'<a href="{esc(x["source_url"])}">{esc(str(x["title"]).split(" (")[0][:48])}</a> '
                        f'<span class="note">{esc(str(x["creator"]).split(" (")[0])}</span>' for x in refs[d.key]) or "-"
        s = rec.scores[d.key]
        rows.append(f'<tr><td><b>{i}. <a href="preview_{d.key}.html">{d.key} · {esc(d.name)}</a></b>'
                    f'{" <span class=label>RECOMMENDED</span>" if d.key == rec.key else ""}</td>'
                    f'<td>{esc(d.audience_label)}</td><td>{esc(d.notice_first)}</td><td>{r}</td>'
                    f'<td>{esc(d.trade_off)}</td><td class="n">{s["total"]}</td></tr>')
    pairs = "".join(f'<li>{p["pair"]}: {"distinct" if p["ok"] else "REJECTED"} - dominant {esc(p["dominant_differs"])}; '
                    f'drill {esc(p["drill_differs"])}</li>' for p in distinct.pairs)
    flags = "".join(f"<li>{esc(w.text)}: <b>{esc(w.reason)}</b></li>" for w in ba.unsupported) or "<li>none</li>"
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Design comparison</title>
<style>{CSS} td{{vertical-align:top}}</style></head><body><div class="wrap">
<div>{labels(vd)}<span class="label">job {esc(job_id)}</span></div>
<h1 style="font-size:20px;margin:14px 0 4px">{esc(ba.title)}</h1>
<p class="headline" style="font-size:15px"><b>Recommendation:</b> {esc(rec.sentence)}</p>
<p class="note">Audience read as <b>{esc(ba.profile)}</b> (scores {esc(ba.profile_scores)}). Choose with
<code>tdb choose {esc(job_id)} A|B|C</code> or <code>tdb choose {esc(job_id)}</code> for a numbered prompt.</p>
<table class="card"><thead><tr><th>Design</th><th>Serves</th><th>Notice first</th><th>References</th>
<th>Main trade-off</th><th class="n">Fit</th></tr></thead><tbody>{"".join(rows)}</tbody></table>
<div class="meta"><div class="card"><h2>Structural distinctness gate</h2><ul>{pairs}</ul></div>
<div class="card"><h2>Brief asks the data cannot answer</h2><ul>{flags}</ul></div>
<div class="card"><h2>Verified metrics (shared by all previews)</h2><ul>
{"".join(f"<li>{esc(m.label)}: {num(vd, k)} <span class=note>{esc(m.provenance)}</span></li>" for k, m in vd.metrics.items())}
</ul></div></div></div>{JS_TOOLTIP}</body></html>"""
