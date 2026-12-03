"""One number-formatting rule for the app's KPI cards and the generated Tableau text calculations.

Dollars: below $1,000 whole dollars ($850), from $1,000 thousands with one decimal ($525.2K), from $1,000,000
millions with two decimals ($1.23M); a trailing ".0" is dropped. Percentages carry one decimal (3.0%).
`signed` prefixes + for positive values (a variance reads +$525.2K, -$85K). The Tableau expressions built
here (`tableau_money`, `tableau_pct`) compute the same text as the Python functions, so a number reads the
same in the app and in the workbook. An arrow is shown only next to a named comparison period.
"""

from __future__ import annotations

import math


def _half_up(x: float, digits: int) -> float:
    """Round half away from zero, like Tableau's ROUND (Python's round() is banker's rounding)."""
    f = 10 ** digits
    return math.copysign(math.floor(abs(x) * f + 0.5) / f, x)


def _g(x: float) -> str:
    """Shortest text of x: 98.0 -> '98', 525.2 -> '525.2' (what Tableau's STR gives for a rounded number)."""
    if x == int(x):
        return str(int(x))  # 1000000.0 -> '1000000', never '1e+06'
    return f"{x:g}" if abs(x) < 1e6 else f"{x:.2f}"


def money(value: float, signed: bool = False) -> str:
    """$850, $525.2K, $1.23M; '-' for negatives, '+' for positives when `signed`."""
    a = abs(value)
    if a >= 1_000_000:
        body = f"${_g(_half_up(a / 1_000_000, 2))}M"
    elif a >= 1_000:
        body = f"${_g(_half_up(a / 1_000, 1))}K"
    else:
        body = f"${_g(_half_up(a, 0))}"
    if value < 0:
        return "-" + body
    return "+" + body if signed and value > 0 else body


def pct(value: float, signed: bool = False) -> str:
    """`value` is a ratio (0.03 -> '3.0%')."""
    text = f"{abs(_half_up(value * 100, 1)):.1f}%"
    if value < 0:
        return "-" + text
    return "+" + text if signed and value > 0 else text


def delta(value: float, unit: str, period: str | None, baseline: float | None = None, style: str = "",
          direction: str = "") -> str:
    """'▲ +$12.4K vs prior month'. Empty without a named comparison period: no period, no arrow.

    With a baseline (a rate measured against a ceiling or target) the delta is the gap to it, and a gap
    between two rates is in percentage points: 13.2% vs a 10% ceiling -> '▲ +3.2 pp vs 10% ceiling'.
    `style` compares against a baseline that is a prior period's value and is empty without one:
    'growth' -> '▲ +8.4% vs PY' (relative change), 'bps' -> '▼ -120 bps vs PY' (gap between two rates),
    'change' -> '▲ +$0.4M vs PY' (difference in dollars).
    `direction` ('higher' or 'lower' is better) adds ' · favorable' or ' · unfavorable' after a non-zero delta."""
    if not period or not period.strip():
        return ""
    if style:
        return _vs_prior(value, baseline, style, period.strip(), direction)
    if baseline is not None:
        value = value - baseline
    if baseline is not None and unit == "pct":
        pp = _half_up(value * 100, 1)
        text = f"{'+' if pp > 0 else '-' if pp < 0 else ''}{abs(pp):.1f} pp"
        shown = pp  # the verdict follows the rounded figure, so '0.0 pp' carries no word
    else:
        text = pct(value, signed=True) if unit == "pct" else money(value, signed=True)
        shown = _half_up(value * 100, 1) if unit == "pct" else _half_up(value, 0)  # the rounded figure decides
    arrow = "▲ " if value > 0 else "▼ " if value < 0 else ""
    return f"{arrow}{text} {period.strip()}{_verdict(shown, direction)}"


def _verdict(shown: float, direction: str) -> str:
    """' · favorable' or ' · unfavorable' for a non-zero change; empty without a direction."""
    if direction not in ("", "higher", "lower"):
        raise ValueError(f"unknown direction '{direction}'")
    if not direction or shown == 0:
        return ""
    good = (shown > 0) == (direction == "higher")
    return " · favorable" if good else " · unfavorable"


def _vs_prior(value: float, baseline: float | None, style: str, period: str, direction: str = "") -> str:
    if baseline is None:
        return ""
    diff = value - baseline
    if style == "growth":
        if abs(baseline) <= 0.005:
            return ""
        g = diff / abs(baseline)
        shown = _half_up(g * 100, 1)
        text = pct(g, signed=True)
    elif style == "bps":
        shown = _half_up(diff * 10000, 0)
        text = f"{'+' if shown > 0 else ''}{int(shown)} bps"
    elif style == "change":
        shown, text = _half_up(diff, 0), money(diff, signed=True)
    else:
        raise ValueError(f"unknown delta style '{style}'")
    arrow = "▲ " if shown > 0 else "▼ " if shown < 0 else ""
    return f"{arrow}{text} {period}{_verdict(shown, direction)}"


def tableau_vs_prior(cur: str, prior: str, style: str, period: str, direction: str = "") -> str:
    """Tableau string expression for delta(cur, ..., baseline=prior, style=style): the same text the app shows.
    The caller decides when there is no prior value to compare with."""
    if style == "growth":
        g = f"(({cur}) - ({prior})) / ABS({prior})"
        shown, text = f"ROUND({g} * 100, 1)", tableau_pct(g, signed=True)
    elif style == "bps":
        shown = f"ROUND((({cur}) - ({prior})) * 10000, 0)"
        text = f'IF {shown} > 0 THEN "+" ELSE "" END + STR(INT({shown})) + " bps"'
    elif style == "change":
        d = f"(({cur}) - ({prior}))"
        shown, text = d, tableau_smoney(d)
    else:
        raise ValueError(f"unknown delta style '{style}'")
    arrow = f'IF {shown} > 0 THEN "▲ " ELSEIF {shown} < 0 THEN "▼ " ELSE "" END'
    if not direction:
        return f'{arrow} + ({text}) + " {period}"'
    if direction not in ("higher", "lower"):
        raise ValueError(f"unknown direction '{direction}'")
    return f'{arrow} + ({text}) + " {period}" + {tableau_verdict(shown, direction)}'


def tableau_verdict(shown: str, direction: str) -> str:
    """Tableau string expression for _verdict(shown, direction): ' · favorable' / ' · unfavorable' / ''."""
    if direction not in ("higher", "lower"):
        raise ValueError(f"unknown direction '{direction}'")
    up, down = ('" · favorable"', '" · unfavorable"') if direction == "higher" else ('" · unfavorable"', '" · favorable"')
    return f'IF {shown} > 0 THEN {up} ELSEIF {shown} < 0 THEN {down} ELSE "" END'


def tableau_money(e: str) -> str:
    """Tableau string expression for money(`e`)."""
    return (f'IF ABS({e}) >= 1000000 THEN "$" + STR(ROUND(ABS({e}) / 1000000, 2)) + "M" '
            f'ELSEIF ABS({e}) >= 1000 THEN "$" + STR(ROUND(ABS({e}) / 1000, 1)) + "K" '
            f'ELSE "$" + STR(ROUND(ABS({e}), 0)) END')


def tableau_smoney(e: str) -> str:
    """Tableau string expression for money(`e`, signed=True)."""
    m = tableau_money(e)
    return f'IF {e} > 0 THEN "+" + ({m}) ELSEIF {e} < 0 THEN "-" + ({m}) ELSE {m} END'


def tableau_pct(e: str, signed: bool = False) -> str:
    """Tableau string expression for pct(`e`): one decimal, ".0" kept."""
    r = f"ROUND(ABS({e}) * 100, 1)"
    body = f'STR({r}) + IF CONTAINS(STR({r}), ".") THEN "" ELSE ".0" END + "%"'
    plus = '"+" + ' if signed else ""
    return f'IF {e} > 0 THEN {plus}{body} ELSEIF {e} < 0 THEN "-" + {body} ELSE {body} END'
