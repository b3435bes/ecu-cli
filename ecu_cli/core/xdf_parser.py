from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
import xml.etree.ElementTree as ET

from ecu_cli.core.xdf_gen import XdfTableSpec


@dataclass
class XdfFlagSpec:
    title: str
    addr: int
    mask: int
    elemsize: int = 1


@dataclass
class XdfTableEntry:
    spec: XdfTableSpec
    equation: str = "X"


def is_xml_xdf(path: Path) -> bool:
    try:
        head = path.read_bytes()[:512].lower()
        return b"<xdfformat" in head or b"<?xml" in head
    except Exception:
        return False


def _parse_int(raw: str | None, default: int = 0) -> int:
    if not raw:
        return default
    s = raw.strip().lower()
    try:
        return int(s, 16) if s.startswith("0x") else int(s)
    except ValueError:
        return default


def _safe_eval_node(node: ast.AST, x_val: float) -> float:
    if isinstance(node, ast.Expression):
        return _safe_eval_node(node.body, x_val)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.Name) and node.id.upper() == "X":
        return float(x_val)
    if isinstance(node, ast.UnaryOp):
        val = _safe_eval_node(node.operand, x_val)
        if isinstance(node.op, ast.UAdd):
            return +val
        if isinstance(node.op, ast.USub):
            return -val
    if isinstance(node, ast.BinOp):
        left = _safe_eval_node(node.left, x_val)
        right = _safe_eval_node(node.right, x_val)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Div):
            return left / right if right != 0 else 0.0
        if isinstance(node.op, ast.Pow):
            return left ** right
    raise ValueError(f"Ekspresi tidak didukung: {ast.dump(node)}")


def eval_equation(equation: str, x_val: float) -> float:
    eq = (equation or "X").strip()
    if not eq:
        return float(x_val)
    # Normalisasi spasi / huruf x kecil menjadi X
    expr = eq.replace("x", "X").replace("^", "**")
    try:
        tree = ast.parse(expr, mode="eval")
        return _safe_eval_node(tree, x_val)
    except Exception:
        return float(x_val)


def _extract_math_equation(parent_el: ET.Element) -> str:
    math_el = parent_el.find("MATH")
    if math_el is not None:
        eq = math_el.attrib.get("equation", "").strip()
        if eq:
            return eq
    return "X"


def parse_xdf_table_entries(xdf_path: Path) -> list[XdfTableEntry]:
    text = xdf_path.read_text(encoding="utf-8", errors="ignore")
    root = ET.fromstring(text)
    entries: list[XdfTableEntry] = []

    for tbl in root.findall(".//XDFTABLE"):
        title_el = tbl.find("title")
        title = title_el.text.strip() if title_el is not None and title_el.text else "Unnamed"

        z_axis = tbl.find("./XDFAXIS[@id='z']")
        x_axis = tbl.find("./XDFAXIS[@id='x']")
        y_axis = tbl.find("./XDFAXIS[@id='y']")
        if z_axis is None:
            continue

        emb = z_axis.find("EMBEDDEDDATA")
        if emb is None:
            continue

        addr = _parse_int(emb.attrib.get("mmedaddress"), 0)
        bits = _parse_int(emb.attrib.get("mmedelementsizebits"), 8)
        elemsize = max(1, bits // 8)
        typeflags = _parse_int(emb.attrib.get("mmedtypeflags"), 0)
        signed = bool(typeflags & 0x01)
        eq = _extract_math_equation(z_axis)

        unit_el = z_axis.find("units")
        unit = unit_el.text.strip() if unit_el is not None and unit_el.text else ""

        def _count(ax) -> int:
            if ax is None:
                return 1
            ic = ax.find("indexcount")
            if ic is not None and ic.text and ic.text.strip().isdigit():
                return max(1, int(ic.text.strip()))
            return 1

        spec = XdfTableSpec(
            title=title,
            addr=addr,
            rows=_count(y_axis),
            cols=_count(x_axis),
            elemsize=elemsize,
            signed=signed,
            unit=unit,
        )
        entries.append(XdfTableEntry(spec=spec, equation=eq))

    for cst in root.findall(".//XDFCONSTANT"):
        title_el = cst.find("title")
        title = title_el.text.strip() if title_el is not None and title_el.text else "Unnamed Constant"
        emb = cst.find("EMBEDDEDDATA")
        if emb is None:
            continue
        addr = _parse_int(emb.attrib.get("mmedaddress"), 0)
        bits = _parse_int(emb.attrib.get("mmedelementsizebits"), 8)
        elemsize = max(1, bits // 8)
        typeflags = _parse_int(emb.attrib.get("mmedtypeflags"), 0)
        signed = bool(typeflags & 0x01)
        eq = _extract_math_equation(cst)

        unit_el = cst.find("units")
        unit = unit_el.text.strip() if unit_el is not None and unit_el.text else ""

        spec = XdfTableSpec(
            title=f"[CONST] {title}",
            addr=addr,
            rows=1,
            cols=1,
            elemsize=elemsize,
            signed=signed,
            unit=unit,
        )
        entries.append(XdfTableEntry(spec=spec, equation=eq))

    return entries


def parse_xdf_tables(xdf_path: Path) -> list[XdfTableSpec]:
    return [e.spec for e in parse_xdf_table_entries(xdf_path)]


def parse_xdf_flags(xdf_path: Path) -> list[XdfFlagSpec]:
    text = xdf_path.read_text(encoding="utf-8", errors="ignore")
    root = ET.fromstring(text)
    flags: list[XdfFlagSpec] = []

    for flg in root.findall(".//XDFFLAG"):
        title_el = flg.find("title")
        title = title_el.text.strip() if title_el is not None and title_el.text else "Unnamed Flag"

        emb = flg.find("EMBEDDEDDATA")
        mask_el = flg.find("mask")
        if emb is None or mask_el is None:
            continue

        addr = _parse_int(emb.attrib.get("mmedaddress"), 0)
        bits = _parse_int(emb.attrib.get("mmedelementsizebits"), 8)
        elemsize = max(1, bits // 8)
        mask = _parse_int(mask_el.text, 0)

        flags.append(XdfFlagSpec(title=title, addr=addr, mask=mask, elemsize=elemsize))

    return flags


def read_flag(data: bytes, flag: XdfFlagSpec) -> bool:
    raw = int.from_bytes(data[flag.addr : flag.addr + flag.elemsize], "little")
    return (raw & flag.mask) == flag.mask


def write_flag(data: bytearray, flag: XdfFlagSpec, enabled: bool) -> None:
    raw = int.from_bytes(data[flag.addr : flag.addr + flag.elemsize], "little")
    if enabled:
        raw |= flag.mask
    else:
        raw &= ~flag.mask
    data[flag.addr : flag.addr + flag.elemsize] = raw.to_bytes(flag.elemsize, "little")
