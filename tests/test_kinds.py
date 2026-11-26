"""One registry of contract kinds: an unknown kind is a clear error, never a silent cash build."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from tdb import data as D
from tdb import derive, paths


def test_every_kind_has_derived_columns_and_every_contract_kind_is_known() -> None:
    assert set(D.KINDS) == set(derive.DERIVED)
    assert [k for k, v in D.KINDS.items() if not v.one_layout] == ["cash"]
    for p in sorted((paths.ROOT / "datasets").glob("*.yaml")):
        D.load_config(p)  # raises on an unknown kind


def test_unknown_kind_fails_with_the_known_kinds(tmp_path: Path) -> None:
    cfg = yaml.safe_load((paths.ROOT / "datasets" / "support_tickets.yaml").read_text())
    cfg["kind"] = "ar_aging"
    p = tmp_path / "x.yaml"
    p.write_text(yaml.safe_dump(cfg))
    with pytest.raises(D.DataContractError, match="unknown kind 'ar_aging'.*cash, sales, variance, ops"):
        D.load_config(p)
    with pytest.raises(D.DataContractError, match="unknown kind"):
        derive.derived_columns("ar_aging")
    assert derive.derived_columns(None) == [] and D.kind_of({}).name == "cash"
