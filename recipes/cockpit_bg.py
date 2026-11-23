"""Render the cockpit background (sidebar, cards, icons, static titles) as a 1280x860 PNG.

The dashboard places transparent-looking (white) Tableau sheets on top of the white cards.
Geometry lives in LAYOUT and is written to layout.json for the Tableau recipe.
Rendering uses headless Chrome; nothing is opened on screen.

Run: uv run python recipes/cockpit_bg.py
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "work" / "cockpit"
W, H = 1280, 860
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

SIDE = 200
X0, PAD, GAP = SIDE + 24, 24, 16
CW = W - X0 - PAD  # 1032

KY, KH = 108, 104
KW = (CW - 3 * GAP) / 4
R2Y, R2H = KY + KH + GAP, 300
COLS2 = [400, 296, 304]
R3Y = R2Y + R2H + GAP
R3H = H - 20 - R3Y
HW = (CW - GAP) / 2
TITLE_H = 46


def _cards() -> dict[str, list[float]]:
    c: dict[str, list[float]] = {}
    for i, k in enumerate(["kpi_rate", "kpi_cash", "kpi_review", "kpi_review_cash"]):
        c[k] = [X0 + i * (KW + GAP), KY, KW, KH]
    x = X0
    for k, w in zip(["status", "reasons", "aging"], COLS2, strict=True):
        c[k] = [x, R2Y, w, R2H]
        x += w + GAP
    c["tiers"] = [X0, R3Y, HW, R3H]
    c["open"] = [X0 + HW + GAP, R3Y, HW, R3H]
    return c


CARDS = _cards()
TITLES = {
    "status": ("Which statuses hold the cash?", "share of payments"),
    "reasons": ("Which reasons hold up the close?", "cash at stake · click to filter"),
    "aging": ("How long has cash waited for review?", "7-day SLA"),
    "tiers": ("Which match tiers clear the most payments?", "payments · cash · open items · click to list them"),
    "open": ("What are the largest open items?", "amount · age in days · red = past 7-day SLA"),
}
KPI_LABELS = {
    "kpi_rate": ("Auto-match rate", "check"),
    "kpi_cash": ("Cash received", "dollar"),
    "kpi_review": ("Waiting for review", "clock"),
    "kpi_review_cash": ("Cash to review", "alert"),
}

ICONS = {  # simple original line icons, 24x24 viewBox
    "check": '<circle cx="12" cy="12" r="9"/><path d="M8 12.5l2.6 2.6L16.5 9"/>',
    "dollar": '<circle cx="12" cy="12" r="9"/><path d="M14.6 9.2c-.5-.9-1.5-1.4-2.6-1.4-1.5 0-2.6.8-2.6 2s1.1 1.7 2.6 2'
              ' 2.6.8 2.6 2-1.1 2-2.6 2c-1.1 0-2.1-.5-2.6-1.4M12 6.5v11"/>',
    "clock": '<circle cx="12" cy="13" r="8"/><path d="M12 9v4l2.8 1.8M9.5 3h5"/>',
    "alert": '<path d="M12 3.5l9 15.5H3z"/><path d="M12 10v4.2M12 16.6v.2"/>',
    "grid": '<rect x="4" y="4" width="6.5" height="6.5" rx="1"/><rect x="13.5" y="4" width="6.5" height="6.5" rx="1"/>'
            '<rect x="4" y="13.5" width="6.5" height="6.5" rx="1"/><rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1"/>',
    "list": '<path d="M9 7h11M9 12h11M9 17h11"/><circle cx="5" cy="7" r="1"/><circle cx="5" cy="12" r="1"/><circle cx="5" cy="17" r="1"/>',
    "logo": '<circle cx="11" cy="11" r="7.5"/><path d="M16.5 16.5L21 21"/><path d="M8 13.5v-3M11 13.5v-6M14 13.5v-4"/>',
}


def icon(name: str, size: int, color: str, stroke: float = 1.8) -> str:
    return (f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="{color}" '
            f'stroke-width="{stroke}" stroke-linecap="round" stroke-linejoin="round">{ICONS[name]}</svg>')


def html() -> str:
    cards = []
    for key, (x, y, w, h) in CARDS.items():
        inner = ""
        if key in TITLES:
            t, note = TITLES[key]
            inner = f'<div class="ct">{t}</div><div class="cn">{note}</div>'
        if key in KPI_LABELS:
            label, ic = KPI_LABELS[key]
            inner = f'<div class="ki">{icon(ic, 22, "#334155")}</div><div class="kl">{label}</div>'
        cards.append(f'<div class="card" style="left:{x}px;top:{y}px;width:{w}px;height:{h}px">{inner}</div>')
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>
*{{margin:0;padding:0;box-sizing:border-box}}
body{{width:{W}px;height:{H}px;background:#F4F6F9;font-family:-apple-system,"Helvetica Neue",Helvetica,Arial,sans-serif;
 position:relative;overflow:hidden;-webkit-font-smoothing:antialiased}}
.side{{position:absolute;left:0;top:0;width:{SIDE}px;height:{H}px;background:#2B3440}}
.brand{{position:absolute;left:24px;top:30px;color:#fff}}
.brand .s{{color:#AAB4C3;font-size:12px;margin-top:14px}}.brand .b{{font-size:22px;font-weight:300;margin-top:2px}}
.nav{{position:absolute;left:16px;width:{SIDE - 32}px;height:40px;border-radius:4px;display:flex;align-items:center;
 gap:12px;padding-left:14px;color:#fff;font-size:13px}}
.nav.on{{background:#3A4656;box-shadow:inset 3px 0 0 #38BDF8}}
.rule{{position:absolute;left:24px;width:{SIDE - 48}px;border-top:1px solid #3E4A5A}}
.foot{{position:absolute;left:24px;bottom:28px;color:#AAB4C3;font-size:10.5px;line-height:1.5}}
.foot b{{color:#fff;font-weight:500;font-size:11.5px}}
.hdr{{position:absolute;left:{X0}px;top:26px}}
.hdr h1{{font-size:24px;font-weight:700;color:#0F172A;letter-spacing:-.2px}}
.hdr p{{font-size:12.5px;color:#64748B;margin-top:6px}}.hdr p b{{color:#0F172A;font-size:14px}}
.lg{{position:absolute;right:{PAD}px;top:34px;display:flex;gap:16px;font-size:11.5px;color:#334155}}
.lg span{{display:flex;align-items:center;gap:6px}}.lg i{{width:10px;height:10px;border-radius:2px;display:inline-block}}
.card{{position:absolute;background:#fff;border-radius:6px;box-shadow:0 1px 2px rgba(15,23,42,.06),0 2px 8px rgba(15,23,42,.05);
 border:1px solid #EBEEF3}}
.ct{{position:absolute;left:20px;top:16px;font-size:14px;font-weight:600;color:#0F172A}}
.cn{{position:absolute;left:20px;top:35px;font-size:11px;color:#94A3B8}}
.ki{{position:absolute;left:16px;top:16px}}
.kl{{position:absolute;left:46px;top:19px;font-size:12.5px;color:#334155}}
</style></head><body>
<div class="side"></div>
<div class="brand">{icon("logo", 34, "#38BDF8", 2)}<div class="s">Cash Reconciliation</div><div class="b">Close Cockpit</div></div>
<div class="nav on" style="top:186px">{icon("grid", 18, "#fff")}Cockpit</div>
<div class="rule" style="top:300px"></div>
<div class="foot"><b>Northwind Outfitters</b><br>Fictional company.<br>Stripe test mode, Plaid Sandbox,<br>Odoo ERP.</div>
<div class="hdr"><h1>Cash reconciliation · November 2026 close</h1>
<p>Showing results for <b>Nov 1–17, 2026</b> &nbsp;·&nbsp; as of Nov 17, 2026 &nbsp;·&nbsp; click a bar to filter</p></div>
<div class="lg"><span><i style="background:#2B3A4A"></i>Auto-matched</span><span><i style="background:#5C6F82"></i>Needs review</span>
<span><i style="background:#D9531E"></i>Unmatched</span></div>
{"".join(cards)}
</body></html>"""


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    src = OUT / "cockpit_bg.html"
    png = OUT / "cockpit_bg.png"
    src.write_text(html())
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=2",
                    f"--window-size={W},{H}", f"--screenshot={png}", src.as_uri()],
                   check=True, capture_output=True)
    layout = {"W": W, "H": H, "side": SIDE, "cards": CARDS, "title_h": TITLE_H,
              "nav_open_items": [16, 236, SIDE - 32, 40], "bg": str(png)}
    (OUT / "layout.json").write_text(json.dumps(layout, indent=1))
    print(f"written {png}")


if __name__ == "__main__":
    main()
