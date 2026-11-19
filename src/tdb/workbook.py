"""Read-only parsing of Tableau .twb XML (sheets, marks, dashboard zones, calculations).

Never writes to the source workbook. Packaged .twbx files are read from the zip in memory.
"""

from __future__ import annotations

import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree as ET

ZONE_UNITS = 100000  # Tableau stores zone geometry in 1/100000 of the dashboard size


@dataclass
class Sheet:
    name: str
    mark: str
    rows: str
    cols: str


@dataclass
class Zone:
    id: str
    name: str | None
    type: str
    px: tuple[int, int, int, int]
    hidden: bool


@dataclass
class Calc:
    caption: str
    name: str
    formula: str


@dataclass
class WorkbookInfo:
    path: Path
    version: str
    sheets: list[Sheet]
    dashboards: dict[str, tuple[int, int]]
    zones: dict[str, list[Zone]]
    calcs: list[Calc]
    actions: list[str] = field(default_factory=list)


def _xml_root(path: Path) -> ET.Element:
    if path.suffix == ".twbx":
        with zipfile.ZipFile(path) as zf:
            twb = next(n for n in zf.namelist() if n.endswith(".twb"))
            return ET.fromstring(zf.read(twb))
    return ET.parse(path).getroot()


def parse(path: Path) -> WorkbookInfo:
    root = _xml_root(path)
    sheets = []
    for ws in root.iter("worksheet"):
        mark = ws.find(".//pane/mark")
        sheets.append(Sheet(
            ws.get("name", ""),
            mark.get("class", "Automatic") if mark is not None else "Automatic",
            (ws.findtext(".//table/rows") or "").strip(),
            (ws.findtext(".//table/cols") or "").strip(),
        ))
    dashboards: dict[str, tuple[int, int]] = {}
    zones: dict[str, list[Zone]] = {}
    for db in root.iter("dashboard"):
        name = db.get("name", "")
        size = db.find("size")
        w = int(size.get("maxwidth", size.get("minwidth", "1200"))) if size is not None else 1200
        h = int(size.get("maxheight", size.get("minheight", "800"))) if size is not None else 800
        dashboards[name] = (w, h)
        zl = []
        for z in db.iter("zone"):
            px = (round(int(z.get("x", 0)) * w / ZONE_UNITS), round(int(z.get("y", 0)) * h / ZONE_UNITS),
                  round(int(z.get("w", 0)) * w / ZONE_UNITS), round(int(z.get("h", 0)) * h / ZONE_UNITS))
            zl.append(Zone(z.get("id", ""), z.get("name"), z.get("type-v2", "worksheet"), px,
                           z.get("hidden-by-user") == "true"))
        zones[name] = zl
    calcs: list[Calc] = []
    seen: set[str] = set()
    for ds in root.iter("datasource"):
        for col in ds.findall("column"):
            calc = col.find("calculation")
            if calc is None or calc.get("formula") is None:
                continue
            key = col.get("name", "")
            if key in seen:
                continue
            seen.add(key)
            calcs.append(Calc(col.get("caption", key), key, calc.get("formula", "")))
    actions = [str(a.get("caption") or a.get("name") or "") for a in root.iter("action")]
    return WorkbookInfo(path, root.get("version", "?"), sheets, dashboards, zones, calcs, actions)
