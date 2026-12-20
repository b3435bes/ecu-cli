from __future__ import annotations

import hashlib
import json
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape


@dataclass
class XdfTableSpec:
    title: str
    addr: int
    rows: int
    cols: int
    elemsize: int
    signed: bool
    unit: str = ""


def _parse_int(val: str | None, default: int = 0) -> int:
    if not val:
        return default
    s = val.strip().lower()
    try:
        return int(s, 16) if s.startswith("0x") else int(float(s))
    except ValueError:
        return default


def parse_xdf_tables(xdf_path: Path) -> list[XdfTableSpec]:
    root = ET.parse(xdf_path).getroot()
    tables: list[XdfTableSpec] = []
    for elem in root.iter():
        if elem.tag.upper() != "XDFTABLE":
            continue
        title = (elem.findtext("title") or elem.attrib.get("uniqueid") or "UNTITLED").strip()
        z_axis = next((c for c in elem if c.tag.upper() == "XDFAXIS" and c.attrib.get("id", "").lower() == "z"), None)
        emb = z_axis.find("EMBEDDEDDATA") if z_axis is not None else None
        if emb is None:
            continue
        addr = _parse_int(emb.attrib.get("mmedaddress"), 0)
        rows = max(1, _parse_int(emb.attrib.get("mmedrowcount"), 1))
        cols = max(1, _parse_int(emb.attrib.get("mmedcolcount"), 1))
        bits = max(8, _parse_int(emb.attrib.get("mmedelementsizebits"), 8))
        signed = bool(_parse_int(emb.attrib.get("mmedtypeflags"), 0) & 1)
        units_el = z_axis.find("units")
        unit = units_el.text.strip() if (units_el is not None and units_el.text) else ""
        tables.append(XdfTableSpec(title, addr, rows, cols, bits // 8, signed, unit))
    return tables


def generate_xdf(bin_path: Path, out_xdf: Path, max_tables: int = 48, write_xdr_manifest: bool = True) -> tuple[Path, Path | None, int]:
    data = bin_path.read_bytes()
    size = len(data)
    candidates: list[tuple[int, int, int]] = []
    i = 0
    while i + 64 <= size and len(candidates) < max_tables:
        chunk = data[i : i + 64]
        if len(set(chunk)) >= 10 and chunk.count(0x00) < 48 and chunk.count(0xFF) < 48:
            rows, cols, span = (16, 16, 256) if (i + 256 <= size and len(set(data[i : i + 256])) >= 24) else (8, 8, 64)
            candidates.append((i, rows, cols))
            i += span
        else:
            i += 16

    out_xdf.parent.mkdir(parents=True, exist_ok=True)
    xml_lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<XDFFORMAT version="1.60">',
        "  <XDFHEADER>",
        f"    <deftitle>AUTO_{escape(bin_path.stem)}</deftitle>",
        f'    <REGION type="0xFFFFFFFF" startaddress="0x0" size="0x{size:X}" name="Binary" />',
        "  </XDFHEADER>",
    ]
    for idx, (addr, rows, cols) in enumerate(candidates, 1):
        xml_lines += [
            f'  <XDFTABLE uniqueid="0x{0x2000 + idx:04X}">',
            f"    <title>AUTO_MAP_{idx:02d}_{rows}x{cols}_0x{addr:04X}</title>",
            '    <XDFAXIS id="z">',
            f'      <EMBEDDEDDATA mmedaddress="0x{addr:X}" mmedelementsizebits="8" mmedrowcount="{rows}" mmedcolcount="{cols}" />',
            '      <MATH equation="X"><VAR id="X" /></MATH>',
            "    </XDFAXIS>",
            "  </XDFTABLE>",
        ]
    xml_lines.append("</XDFFORMAT>")
    out_xdf.write_text("\n".join(xml_lines), encoding="utf-8")

    manifest_path: Path | None = None
    if write_xdr_manifest:
        manifest_path = out_xdf.with_suffix(".xdr.json")
        payload = {
            "source_bin": bin_path.name,
            "size_bytes": size,
            "sha256": hashlib.sha256(data).hexdigest(),
            "tables": [{"addr": f"0x{a:04X}", "rows": r, "cols": c} for a, r, c in candidates],
        }
        manifest_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return out_xdf, manifest_path, len(candidates)
