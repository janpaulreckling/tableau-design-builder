"""Build close_v9.twb: the cash-reconciliation close dashboard in a fintech-SaaS card layout.

Base: close.twb at commit 5781632 of cash-reconciliation-engine (it still has the KPI tiles,
'Match rate by tier', the viz-in-tooltip sheet and the open-items panel). Read via `git show`;
the recon repo is never written. Output: work/v9/close_v9.twb (data path made absolute).

Also writes templates/finance_close.twb, the reusable blueprint for the template library: same layout,
recoloured to a muted slate palette with one accent (burnt orange = needs action), dataset-specific
text (client, month, counts) made generic, and the text connection pointed at '.' so the workbook
reads its CSV from whatever folder it is copied into.

Run: uv run python recipes/close_v9.py
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from tdb import twb_build  # noqa: E402

RECON = Path.home() / "vibecode" / "cash-reconciliation-engine"
BASE_COMMIT = "5781632"
OUT = ROOT / "work" / "v9" / "close_v9.twb"
DASH = "Close dashboard"
W, H = 1280, 860
U = 100000

INK, MUTED, BORDER, CANVAS = "#0F172A", "#64748B", "#E5E7EB", "#F4F6F9"
C_AUTO, C_REVIEW, C_UNM = "#1D4ED8", "#64748B", "#D95F02"
# Aging: one-hue violet ramp, same as the cockpit. Warm steps read as Unmatched / Blocked under
# red-green colour blindness; violet keeps OKLab distance >= 13.8 (x100) to every status colour
# for normal vision and >= 6.3 under CVD, where the bucket labels on the axis carry the rest.
C_AGE = {"0-3 days": "#CCA0FD", "4-7 days": "#B07BE6", "8-14 days": "#915DC5", "15+ days": "#5F3487"}
C_SLA = "#DC2626"  # "Past 7d SLA" tag text: a status warning, independent of the aging ramp
REVIEW_STATUSES = ["Matched, needs review", "Unmatched"]

# Template palette: muted slate, one accent. Colour only marks what needs action.
TEMPLATE_OUT = ROOT / "templates" / "finance_close.twb"
ACCENT = "#D9531E"
SLATE = "#334155"
TEMPLATE_RECOLOR = {C_AUTO: SLATE, C_UNM: ACCENT, C_SLA: ACCENT, "#B91C1C": ACCENT, "#15803D": SLATE}
# Every aging bucket a dataset may carry, in reading order: the contract's aging_order
# (datasets/cash_recon.yaml) plus v9's legacy "15+ days". A bucket missing here would be drawn in
# Tableau's default palette and sorted alphabetically, so the list is written out in full.
# Past the 7-day SLA = accent; inside the SLA = two grays.
TEMPLATE_AGE = {"0-3 days": "#CBD5E1", "4-7 days": "#94A3B8", "8-14 days": ACCENT, "15-30 days": ACCENT,
                "30+ days": ACCENT, "15+ days": ACCENT}
TEMPLATE_TEXT = [  # (v9 text, generic text): every pair must hit, so a recipe change cannot slip through
    ("Cash Reconciliation · November 2026 Close", "Cash Reconciliation · Period Close"),
    ("Northwind Outfitters · Stripe &amp; bank receipts vs. ERP invoices · as of Nov 17, 2026 · Click any bar to filter · USD",
     "Card payments &amp; bank receipts vs. ERP invoices · Click any bar to filter · USD"),
    ("Share of all 58 November payments by match tier and outcome", "Share of all payments in the period by match tier and outcome"),
    ("Open items · 14 payments waiting for review", "Open items · payments waiting for review"),
    ("View 14 Open Items", "View Open Items"),
    (" payment(s), as of Nov 17, 2026</run>", " payment(s)</run>"),
    ("of all November payments", "of all payments in the period"),  # tooltips inherited from the base
    (", November 2026 close", ", period close"),
    ("Where November&apos;s cash went", "Where the period&apos;s cash went"),  # 'Cash waterfall' sheet title
]
Q = "&quot;"
KPI_SHEETS = "KPI rate,KPI rate bar,KPI payments,KPI review,KPI cash"


def u(x: int, y: int, w: int, h: int) -> str:
    return (f'x="{round(x * U / W)}" y="{round(y * U / H)}" w="{round(w * U / W)}" h="{round(h * U / H)}"')


def card_style(padding: int = 16, border: bool = True) -> str:
    b = (f"<format attr='border-color' value='{BORDER}' /><format attr='border-style' value='solid' />"
         f"<format attr='border-width' value='1' />") if border else "<format attr='border-style' value='none' />"
    return (f"<zone-style>{b}<format attr='margin' value='0' /><format attr='padding' value='{padding}' />"
            f"<format attr='background-color' value='#FFFFFF' /></zone-style>")


def plain_style() -> str:
    return ("<zone-style><format attr='border-style' value='none' /><format attr='margin' value='0' />"
            "<format attr='padding' value='0' /></zone-style>")


def run(text: str, size: int, color: str, font: str = "Tableau Book", align: str = "") -> str:
    a = f" fontalignment='{align}'" if align else ""
    return f"<run fontcolor='{color}' fontname='{font}' fontsize='{size}'{a}>{text}</run>"


NL = "<run>Æ&#10;</run>"


def ref(field: str) -> str:
    return f"&lt;[federated.cash].[{field}]&gt;"


# --------------------------------------------------------------------------- new calcs
REVIEW = f"[status]&lt;&gt;{Q}Auto-matched{Q}"
NEW_CALCS = [
    # name, caption, datatype, role, type, formula, instance[, default-format]
    # KPI values use {FIXED : ...} so the cards always show the whole close: FIXED is
    # computed before dimension filters, so the charts' filter actions do not move them.
    ("Calc_k_rate", "Auto-match rate (whole close)", "real", "measure", "quantitative",
     f"MIN({{FIXED : SUM(IIF([status]={Q}Auto-matched{Q},1,0))}}) / MIN({{FIXED : SUM([Number of Records])}})",
     "usr:Calc_k_rate:qk", "p0%"),
    ("Calc_k_gap", "Gap to target (whole close)", "real", "measure", "quantitative",
     "ROUND(([Calc_k_rate] - 0.85) * 100, 0)", "usr:Calc_k_gap:qk",
     f"n+#,##0{Q} pp{Q};−#,##0{Q} pp{Q}"),
    ("Calc_k_n", "Payments (whole close)", "integer", "measure", "quantitative",
     "MIN({FIXED : SUM([Number of Records])})", "usr:Calc_k_n:qk"),
    ("Calc_k_review", "To review (whole close)", "integer", "measure", "quantitative",
     f"MIN({{FIXED : SUM(IIF({REVIEW},1,0))}})", "usr:Calc_k_review:qk"),
    ("Calc_k_review_usd", "Cash to review (whole close)", "real", "measure", "quantitative",
     f"MIN({{FIXED : SUM(IIF({REVIEW},[amount_usd],0))}})", "usr:Calc_k_review_usd:qk",
     f"c{Q}${Q}#,##0;-{Q}${Q}#,##0"),
    ("Calc_cash_k", "Cash received (K)", "string", "measure", "nominal",
     f"{Q}${Q} + STR(INT(ROUND(MIN({{FIXED : SUM([amount_usd])}}) / 1000, 0))) + {Q}K{Q}", "usr:Calc_cash_k:nk"),
    ("Calc_n_unm", "Unmatched payments", "integer", "measure", "quantitative",
     f"MIN({{FIXED : SUM(IIF([status]={Q}Unmatched{Q},1,0))}})", "usr:Calc_n_unm:qk"),
    ("Calc_n_rev", "Needs-review payments", "integer", "measure", "quantitative",
     f"MIN({{FIXED : SUM(IIF([status]={Q}Matched, needs review{Q},1,0))}})", "usr:Calc_n_rev:qk"),
    ("Calc_usd_unm_k", "Unmatched cash (K)", "string", "measure", "nominal",
     f"{Q}${Q} + STR(ROUND(MIN({{FIXED : SUM(IIF([status]={Q}Unmatched{Q},[amount_usd],0))}}) / 1000, 1)) + {Q}K{Q}",
     "usr:Calc_usd_unm_k:nk"),
    ("Calc_usd_rev_k", "Needs-review cash (K)", "string", "measure", "nominal",
     f"{Q}${Q} + STR(ROUND(MIN({{FIXED : SUM(IIF([status]={Q}Matched, needs review{Q},[amount_usd],0))}}) / 1000, 1)) + {Q}K{Q}",
     "usr:Calc_usd_rev_k:nk"),
    ("Calc_status_short", "Status", "string", "dimension", "nominal",
     f"IF [status] = {Q}Matched, needs review{Q} THEN {Q}Review{Q} ELSE [status] END", "none:Calc_status_short:nk"),
    ("Calc_ref", "Ref", "string", "dimension", "nominal", f"{Q}…{Q} + RIGHT([source_id], 6)", "none:Calc_ref:nk"),
    ("Calc_sla_tag", "SLA tag", "string", "dimension", "nominal",
     f"IF [age_days] &gt; 7 THEN {Q} · Past 7d SLA{Q} ELSE {Q}{Q} END", "none:Calc_sla_tag:nk"),
]


def coldef(c: tuple[str, ...]) -> str:
    name, cap, dt, role, typ, formula = c[:6]
    fmt = f" default-format='{c[7]}'" if len(c) > 7 else ""
    return (f"<column caption='{cap}' datatype='{dt}' name='[{name}]' role='{role}' type='{typ}'{fmt}>"
            f"<calculation class='tableau' formula='{formula}'></calculation></column>")


def colinst(c: tuple[str, ...]) -> str:
    name, _, _, role, typ, _, inst = c[:7]
    deriv = "User" if role == "measure" else "None"
    return f"<column-instance column='[{name}]' derivation='{deriv}' name='[{inst}]' pivot='key' type='{typ}' />"


CALC = {c[0]: c for c in NEW_CALCS}


def sheet(text: str, name: str) -> re.Match[str]:
    m = re.search(r"<worksheet name='%s'>.*?</worksheet>" % re.escape(name), text, re.S)
    if not m:
        raise SystemExit(f"worksheet {name} missing")
    return m


def edit_sheet(text: str, name: str, fn) -> str:  # type: ignore[no-untyped-def]
    m = sheet(text, name)
    return text.replace(m.group(0), fn(m.group(0)), 1)


def add_deps(ws: str, xml: str) -> str:
    """Insert into the federated.cash dependency block (a sheet may also have a Parameters block)."""
    m = re.search(r"<datasource-dependencies datasource='federated.cash'>.*?</datasource-dependencies>", ws, re.S)
    assert m, "no federated.cash dependencies"
    block = m.group(0)
    return ws.replace(block, block[: -len("</datasource-dependencies>")] + xml + "</datasource-dependencies>", 1)


def add_fields(ws: str, names: list[str]) -> str:
    deps = "".join(coldef(CALC[n]) + colinst(CALC[n]) for n in names if f"name='[{n}]'" not in ws)
    ws = add_deps(ws, deps)
    enc = "".join(f"<text column='[federated.cash].[{CALC[n][6]}]' />" for n in names)
    return ws.replace("<encodings>", "<encodings>" + enc, 1)


def set_label(ws: str, runs: str) -> str:
    return re.sub(r"<customized-label>.*?</customized-label>",
                  f"<customized-label><formatted-text>{runs}</formatted-text></customized-label>", ws, count=1, flags=re.S)


def set_title(ws: str, title: str, subtitle: str) -> str:
    t = (f"<layout-options><title><formatted-text>{run(title, 13, INK, 'Tableau Semibold')}{NL}"
         f"{run(subtitle, 9, MUTED)}</formatted-text></title></layout-options>")
    if "<layout-options>" in ws:
        return re.sub(r"<layout-options>.*?</layout-options>", t, ws, count=1, flags=re.S)
    return ws.replace(">", ">" + t, 1)


def ban(value: str, color: str, label: str, sub: str) -> str:
    return (run(value, 26, color, "Tableau Bold") + NL + run(label, 10, INK, "Tableau Semibold") + NL
            + run(sub, 9, MUTED))


def main() -> None:
    text = subprocess.run(["git", "-C", str(RECON), "show", f"{BASE_COMMIT}:bi/close.twb"],
                          capture_output=True, text=True, check=True).stdout

    # data path, palettes
    text = text.replace("<connection class='textscan' directory='.'",
                        f"<connection class='textscan' directory='{RECON / 'bi'}'")
    text = text.replace(f"<map to='#B45309'><bucket>{Q}Unmatched{Q}</bucket></map>",
                        f"<map to='{C_UNM}'><bucket>{Q}Unmatched{Q}</bucket></map>")
    for bucket, col in C_AGE.items():
        text = re.sub(r"<map to='#[0-9A-Fa-f]{6}'><bucket>%s%s%s</bucket></map>" % (Q, re.escape(bucket), Q),
                      f"<map to='{col}'><bucket>{Q}{bucket}{Q}</bucket></map>", text)

    # datasource calcs
    ws0 = text.index("<worksheets>")
    anchor = re.search(r"<column [^>]*name='\[Calc_age\]'[^>]*>.*?</column>", text[:ws0], re.S)
    assert anchor
    text = text[:anchor.end()] + "".join(coldef(c) for c in NEW_CALCS) + text[anchor.end():]

    # ---- BAN cards
    def kpi_rate(ws: str) -> str:
        ws = add_fields(ws, ["Calc_k_rate", "Calc_k_gap"])
        return set_label(ws, ban(ref("usr:Calc_k_rate:qk"), C_AUTO, "Auto-matched",
                                 f"Target: 85% ({ref('usr:Calc_k_gap:qk')})"))

    def kpi_rate_bar(ws: str) -> str:
        ws = add_deps(ws, coldef(CALC["Calc_k_rate"]) + colinst(CALC["Calc_k_rate"]))
        return ws.replace("[federated.cash].[usr:Calc_rate:qk]", "[federated.cash].[usr:Calc_k_rate:qk]")

    def kpi_cash_received(ws: str) -> str:
        ws = add_fields(ws, ["Calc_cash_k", "Calc_k_n"])
        return set_label(ws, ban(ref("usr:Calc_cash_k:nk"), INK, "Cash received",
                                 f"{ref('usr:Calc_k_n:qk')} customer payments"))

    def kpi_items(ws: str) -> str:
        ws = add_fields(ws, ["Calc_k_review", "Calc_n_unm", "Calc_n_rev"])
        return set_label(ws, ban(ref("usr:Calc_k_review:qk"), INK, "Items waiting for review",
                                 f"{ref('usr:Calc_n_unm:qk')} unmatched · {ref('usr:Calc_n_rev:qk')} needs review"))

    def kpi_cash_review(ws: str) -> str:
        ws = add_fields(ws, ["Calc_k_review_usd", "Calc_usd_unm_k", "Calc_usd_rev_k"])
        return set_label(ws, ban(ref("usr:Calc_k_review_usd:qk"), INK, "Cash awaiting review",
                                 f"{ref('usr:Calc_usd_unm_k:nk')} unmatched · {ref('usr:Calc_usd_rev_k:nk')} review"))

    text = edit_sheet(text, "KPI rate", kpi_rate)
    text = edit_sheet(text, "KPI rate bar", kpi_rate_bar)

    # open-items overlay: short status and reference instead of truncated 40-char ids
    def open_items(ws: str) -> str:
        ws = add_deps(ws, "".join(coldef(CALC[n]) + colinst(CALC[n]) for n in ("Calc_status_short", "Calc_ref")))
        ws = re.sub(r"<rows>(.*?)</rows>", lambda m: "<rows>" + m.group(1)
                    .replace("[federated.cash].[none:status:nk]", "[federated.cash].[none:Calc_status_short:nk]")
                    .replace("[federated.cash].[none:source_id:nk]", "[federated.cash].[none:Calc_ref:nk]") + "</rows>",
                    ws, count=1, flags=re.S)
        ws = ws.replace("column='[federated.cash].[none:source_id:nk]' direction",
                        "column='[federated.cash].[none:Calc_ref:nk]' direction")
        ws = ws.replace("column='[federated.cash].[none:status:nk]' direction",
                        "column='[federated.cash].[none:Calc_status_short:nk]' direction")
        return ws.replace("<encodings>", "<encodings><lod column='[federated.cash].[none:source_id:nk]' />", 1)
    text = edit_sheet(text, "Action_Table", open_items)
    text = edit_sheet(text, "KPI payments", kpi_cash_received)
    text = edit_sheet(text, "KPI review", kpi_items)
    text = edit_sheet(text, "KPI cash", kpi_cash_review)

    # ---- charts: titles, labels
    text = edit_sheet(text, "Match rate by tier", lambda ws: set_title(
        ws, "Match rate by tier", "Share of all 58 November payments by match tier and outcome · click a bar to filter"))
    text = edit_sheet(text, "Exception queue by reason", lambda ws: set_title(
        ws, "Exception queue · cash at stake by reason (USD)", "Unmatched and needs-review payments, largest first"))

    def aging(ws: str) -> str:
        # Same scope as the queue it filters: both review statuses. With only 'Unmatched', a click on
        # '0-3 days' (5 payments) listed 10 in the open-items table.
        members = "".join(f"<groupfilter function='member' level='[none:status:nk]' member='{Q}{m}{Q}' />"
                          for m in REVIEW_STATUSES)
        ws, n = re.subn(r"(<filter class='categorical' column='\[federated\.cash\]\.\[none:status:nk\]'>"
                        r"<groupfilter function='union'[^>]*>).*?(</groupfilter></filter>)",
                        lambda m: m.group(1) + members + m.group(2), ws, count=1, flags=re.S)
        assert n == 1, "aging sheet has no status filter"
        ws = set_title(ws, "Cash awaiting review by age (USD)",
                       "SLA scale: 0–3 days · 4–7 days · 8–14 days = past the 7-day SLA")
        ws = add_deps(ws, coldef(CALC["Calc_sla_tag"]) + colinst(CALC["Calc_sla_tag"]))
        ws = ws.replace("<text column='[federated.cash].[none:Calc_sla_note:nk]' />",
                        "<text column='[federated.cash].[none:Calc_sla_tag:nk]' />")
        return set_label(ws, run(f"{ref('none:Calc_prefix:nk')}{ref('usr:Calc_metric:qk')}", 10, INK)
                         + run(ref("none:Calc_sla_tag:nk"), 10, C_SLA, "Tableau Semibold"))
    text = edit_sheet(text, "Unmatched cash aging", aging)

    # ---- dashboard zones (fresh layout)
    dm = re.search(r"<dashboard name='%s'>.*?</dashboard>" % DASH, text, re.S)
    assert dm
    dash = dm.group(0)

    zones_el = ET.fromstring(dash[dash.index("<zones>"):dash.index("</zones>") + len("</zones>")])

    def zone_xml(zid: str) -> str:
        el = next((z for z in zones_el.iter("zone") if z.get("id") == zid), None)
        assert el is not None, zid
        el.tail = None
        return ET.tostring(el, encoding="unicode")

    def place(zid: str, x: int, y: int, w: int, h: int, style: str, extra: str = "") -> str:
        z = zone_xml(zid)
        name = re.search(r"name=[\"']([^\"']*)[\"']", z)
        assert name
        return (f'<zone {u(x, y, w, h)} id="{zid}" name="{name.group(1)}" show-title="{ "true" if extra == "title" else "false"}">'
                f"{style}</zone>")

    pad, gap = 12, 12
    cw = (W - 2 * pad - 3 * gap) // 4
    header_y, kpi_y, main_y = pad, pad + 65 + gap, pad + 65 + gap + 115 + gap
    bottom_y = main_y + 240 + gap
    bottom_h = H - pad - bottom_y
    left_w = round((W - 2 * pad - gap) * 0.58)
    right_w = W - 2 * pad - gap - left_w

    title = (f'<zone {u(pad, header_y, 700, 65)} id="2" type-v2="text"><formatted-text>'
             f"{run('Cash Reconciliation · November 2026 Close', 20, INK, 'Tableau Bold')}{NL}"
             f"{run('Northwind Outfitters · Stripe &amp; bank receipts vs. ERP invoices · as of Nov 17, 2026 · Click any bar to filter · USD', 9, MUTED)}"
             f"</formatted-text>{plain_style()}</zone>")
    legend = (f'<zone {u(W - pad - 470, header_y + 2, 470, 24)} id="70" type-v2="text"><formatted-text>'
              f"{run('■ ', 11, C_AUTO, align='2')}{run('Auto-matched     ', 9, INK, align='2')}"
              f"{run('■ ', 11, C_REVIEW, align='2')}{run('Needs review     ', 9, INK, align='2')}"
              f"{run('■ ', 11, C_UNM, align='2')}{run('Unmatched', 9, INK, align='2')}"
              f"</formatted-text>{plain_style()}</zone>")
    k1x = pad
    kpi1 = (f'<zone {u(k1x, kpi_y, cw, 115)} id="80" param="vert" type-v2="layout-flow">'
            f'<zone {u(k1x, kpi_y, cw, 99)} id="3" name="KPI rate" show-title="false">'
            f"<zone-style><format attr='border-style' value='none' /><format attr='margin' value='0' />"
            f"<format attr='padding' value='4' /><format attr='background-color' value='#FFFFFF' /></zone-style></zone>"
            f'<zone {u(k1x, kpi_y + 99, cw, 16)} fixed-size="16" is-fixed="true" id="29" name="KPI rate bar" show-title="false">'
            f"<zone-style><format attr='border-style' value='none' /><format attr='margin' value='0' />"
            f"<format attr='padding' value='4' /><format attr='background-color' value='#FFFFFF' /></zone-style></zone>"
            f"{card_style(0)}</zone>")
    kpis = [kpi1] + [place(z, pad + i * (cw + gap), kpi_y, cw, 115, card_style(12)) for i, z in
                     enumerate(["4", "5", "6"], start=1)]
    main = place("8", pad, main_y, W - 2 * pad, 240, card_style(), "title")
    left = place("9", pad, bottom_y, left_w, bottom_h, card_style(), "title")
    right = place("10", pad + left_w + gap, bottom_y, right_w, bottom_h, card_style(), "title")
    root = (f'<zone h="{U}" id="1" type-v2="layout-basic" w="{U}" x="0" y="0">'
            + title + legend + "".join(kpis) + main + left + right + "</zone>")

    # floating: open-items panel (hidden by default) + toggle button in the header
    panel = zone_xml("40")
    panel = re.sub(r"^<zone [^>]*>", f'<zone {u(pad, kpi_y, W - 2 * pad, H - pad - kpi_y)} hidden-by-user="true" id="40" '
                   f'param="vert" type-v2="layout-flow">', panel, count=1)
    panel = panel.replace("Open items · needs review and unmatched", "Open items · 14 payments waiting for review")
    pe = ET.fromstring(panel)
    twb_build._layout_children(pe, (W, H))
    for z in pe.iter("zone"):
        if z is not pe:
            z.set("hidden-by-user", "true")
    panel = ET.tostring(pe, encoding="unicode")
    button = zone_xml("43")
    button = re.sub(r"^<zone [^>]*>", f'<zone {u(W - pad - 170, header_y + 32, 170, 30)} id="43" type-v2="dashboard-object">',
                    button, count=1)
    button = button.replace("View 14 open items", "View 14 Open Items")
    zones = f"<zones>{root}{panel}{button}</zones>"
    new_dash = re.sub(r"<zones>.*</zones>", lambda _: zones, dash, count=1, flags=re.S)
    new_dash = re.sub(r"<size [^>]*/>", f"<size maxheight='{H}' maxwidth='{W}' minheight='{H}' minwidth='{W}' sizing-mode='fixed' />",
                      new_dash, count=1)
    new_dash = re.sub(r"(<style><style-rule element='table'><format attr='background-color' value=')#[0-9A-Fa-f]{6}",
                      rf"\g<1>{CANVAS}", new_dash, count=1)
    text = text.replace(dash, new_dash)

    # viewpoints = sheets on the dashboard
    placed = ["KPI rate", "KPI rate bar", "KPI payments", "KPI review", "KPI cash", "Match rate by tier",
              "Exception queue by reason", "Unmatched cash aging", "Action_Table"]
    vps = "".join(f"<viewpoint name='{n}'><zoom type='entire-view' /></viewpoint>" for n in placed)
    text = re.sub(r"(<window class='dashboard'[^>]*name='%s'>\s*)<viewpoints>.*?</viewpoints>" % DASH,
                  lambda m: m.group(1) + f"<viewpoints>{vps}</viewpoints>", text, count=1, flags=re.S)

    # actions: each chart filters the others by its own field only; drop the waterfall action
    fields = {"Match rate by tier": "match_tier", "Exception queue by reason": "exception_reason",
              "Unmatched cash aging": "aging_bucket"}
    for am in list(re.finditer(r"<action caption='([^']*)' name='[^']*'>.*?</action>", text, re.S)):
        act = am.group(0)
        src = re.search(r"worksheet='([^']*)'", act)
        if src and src.group(1) == "Cash waterfall":
            text = text.replace(act, "")
            continue
        if src and src.group(1) in fields and "special-fields' value='all'" in act:
            f = fields[src.group(1)]
            link = (f"<link caption='{am.group(1)}' delimiter=',' escape='\\' expression='tsl:Close%20dashboard?"
                    f"%5Bfederated.cash%5D.%5B{f}%5D~s0=&lt;[{f}]~na&gt;' include-null='true' multi-select='true' "
                    f"url-escape='true' />")
            new = re.sub(r"\s*<param name='special-fields' value='all' />", "", act)
            new = new.replace("<command command='tsc:tsl-filter'>", link + "<command command='tsc:tsl-filter'>", 1)
            # KPI cards always show the whole close; only the three charts filter each other
            new = re.sub(r"<param name='exclude' value='([^']*)' />",
                         lambda m: f"<param name='exclude' value='{m.group(1)},{KPI_SHEETS}' />", new, count=1)
            text = text.replace(act, new)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text, encoding="utf-8")
    report = checks(text)
    for k, v in report.items():
        print(f"{k:34} {v}")
    print(f"written {OUT}")

    tpl = to_template(text)
    TEMPLATE_OUT.parent.mkdir(parents=True, exist_ok=True)
    TEMPLATE_OUT.write_text(tpl, encoding="utf-8")
    # no_hidden_zones is informational here: the open-items panel is hidden on purpose behind the
    # "View Open Items" toggle button (zone 43), exactly as in v9.
    info = ("floating_zones", "canvas_px", "actions_all_fields_left", "calcs_added", "no_hidden_zones")
    bad = {k: v for k, v in checks(tpl).items() if v is not True and k not in info}
    if bad:
        raise SystemExit(f"template checks failed: {bad}")
    print(f"written {TEMPLATE_OUT}")


def to_template(text: str) -> str:
    """v9 -> reusable blueprint: one accent colour, generic text, relative data path."""
    for old, new in TEMPLATE_TEXT:
        if old not in text:
            raise SystemExit(f"template text not found in v9: {old!r}")
        text = text.replace(old, new)
    for old, new in TEMPLATE_RECOLOR.items():
        text = re.sub(re.escape(old), new, text, flags=re.I)
    # aging: rewrite each colour encoding and the manual sort with the full bucket list
    maps = "".join(f"<map to='{col}'><bucket>{Q}{b}{Q}</bucket></map>" for b, col in TEMPLATE_AGE.items())
    text, n_enc = re.subn(r"(<encoding attr='color' field='[^']*none:aging_bucket:nk\]' type='palette'>).*?(</encoding>)",
                          lambda m: m.group(1) + maps + m.group(2), text, flags=re.S)
    order = "".join(f"<bucket>{Q}{b}{Q}</bucket>" for b in TEMPLATE_AGE)
    text, n_sort = re.subn(r"(<sort class='manual' column='[^']*none:aging_bucket:nk\]' direction='ASC'><dictionary>).*?(</dictionary>)",
                           lambda m: m.group(1) + order + m.group(2), text, flags=re.S)
    if n_enc == 0 or n_sort == 0:
        raise SystemExit(f"template: aging encodings={n_enc} sorts={n_sort}; expected both")
    text, n = re.subn(r"(<connection class='textscan' directory=')[^']*(')", r"\1.\2", text)
    if n == 0:
        raise SystemExit("template: no text-file connection found")
    return text


def checks(text: str) -> dict[str, object]:
    ET.fromstring(text.encode())
    worksheets = set(re.findall(r"<worksheet name='([^']*)'", text))
    out: dict[str, object] = dict(twb_build.validate(text, DASH, (W, H), worksheets))
    # no static mark colour on a sheet that encodes colour by a field
    bad = []
    for name in worksheets:
        ws = sheet(text, name).group(0)
        if "<color column=" in ws and "attr='mark-color'" in ws:
            bad.append(name)
    out["no_static_color_over_palette"] = bad or True
    out["actions_all_fields_left"] = len(re.findall(r"special-fields' value='all'", text))
    out["calcs_added"] = sum(f"name='[{c[0]}]'" in text for c in NEW_CALCS)
    return out


if __name__ == "__main__":
    main()
