"""The dashboard recipes share one set of XML helpers (src/tdb/twb_kit.py) instead of private copies.
Byte equality of each recipe's output with its committed template is pinned in the per-template tests."""

from __future__ import annotations

import re

import pytest

from tdb import paths, twb_kit

SHARED = ["esc", "run", "formatted", "lines", "tooltip", "zone_box", "sheet", "kpi_sheet", "column_xml", "deps_of"]


@pytest.mark.parametrize("name", ["sales_growth", "finance_variance", "ops_sla"])
def test_recipe_uses_the_shared_kit_and_redefines_none_of_it(name: str) -> None:
    src = (paths.ROOT / "recipes" / f"{name}.py").read_text(encoding="utf-8")
    assert "from tdb.twb_kit import" in src and "K = Kit(" in src
    redefined = [f for f in SHARED if re.search(rf"^def {f}\(", src, flags=re.M)]
    redefined += [c for c in ("CHART_STYLE", "CARD_STYLE", "HEADER") if re.search(rf"^{c} = ", src, flags=re.M)]
    assert not redefined, f"{name} redefines {redefined}; use src/tdb/twb_kit.py"


def test_zone_box_edges_never_overlap() -> None:
    a = twb_kit.zone_box(0, 0, 427, 100)
    b = twb_kit.zone_box(427, 0, 427, 100)
    xa, wa = (int(v) for v in re.findall(r'(?:x|w)="(\d+)"', a))
    xb = int(re.findall(r'x="(\d+)"', b)[0])
    assert xa + wa == xb
