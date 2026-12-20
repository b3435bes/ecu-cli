from __future__ import annotations

from ecu_cli.core.xdf_gen import XdfTableSpec

HEAT_CHARS = " .:-=+*#%@"
BAR_CHARS = " ▁▂▃▄▅▆▇█"


def render_heatmap(data: bytes, width: int = 64, rows: int = 16) -> str:
    total = len(data)
    if total == 0:
        return "(file kosong)"
    step = max(1, total // (width * rows))
    lines = [f"--- HEATMAP ({total} bytes | 0x0000..0x{total - 1:X}) ---"]
    for r in range(rows):
        offset = r * width * step
        chars = []
        for c in range(width):
            pos = offset + c * step
            if pos >= total:
                chars.append(" ")
            else:
                chunk = data[pos : min(total, pos + step)]
                avg = sum(chunk) / len(chunk)
                chars.append(HEAT_CHARS[min(len(HEAT_CHARS) - 1, int(avg / 256 * len(HEAT_CHARS)))])
        lines.append(f"{offset:04X} |{''.join(chars)}|")
    return "\n".join(lines)


def read_grid(data: bytes, tbl: XdfTableSpec) -> list[list[int]]:
    grid: list[list[int]] = []
    for r in range(tbl.rows):
        row = []
        for c in range(tbl.cols):
            idx = tbl.addr + (r * tbl.cols + c) * tbl.elemsize
            val = int.from_bytes(data[idx : idx + tbl.elemsize], "little", signed=tbl.signed) if idx + tbl.elemsize <= len(data) else 0
            row.append(val)
        grid.append(row)
    return grid


def write_grid(buf: bytearray, tbl: XdfTableSpec, grid: list[list[float]]) -> None:
    max_val = (1 << (tbl.elemsize * 8 - 1)) - 1 if tbl.signed else (1 << (tbl.elemsize * 8)) - 1
    min_val = -(1 << (tbl.elemsize * 8 - 1)) if tbl.signed else 0
    for r, row in enumerate(grid):
        for c, val in enumerate(row):
            idx = tbl.addr + (r * tbl.cols + c) * tbl.elemsize
            if idx + tbl.elemsize <= len(buf):
                clamped = max(min_val, min(max_val, int(round(val))))
                buf[idx : idx + tbl.elemsize] = clamped.to_bytes(tbl.elemsize, "little", signed=tbl.signed)


def apply_math(grid: list[list[int]], expr: str) -> list[list[float]]:
    expr = expr.strip()
    op, num = expr[0], float(expr[1:].strip().replace(",", "."))
    ops = {
        "+": lambda v: v + num,
        "-": lambda v: v - num,
        "*": lambda v: v * num,
        "=": lambda _v: num,
        "%": lambda v: v * (1.0 + num / 100.0),
    }
    if op not in ops:
        raise ValueError("Operator harus +, -, *, %, atau =")
    return [[ops[op](v) for v in row] for row in grid]


def render_table(grid: list[list[int]], tbl: XdfTableSpec) -> str:
    flat = [v for row in grid for v in row]
    mn, mx = (min(flat), max(flat)) if flat else (0, 0)
    span = max(1, mx - mn)
    lines = [f"=== {tbl.title} @ 0x{tbl.addr:04X} ({tbl.rows}x{tbl.cols}) {tbl.unit} | min={mn} max={mx} ==="]
    if tbl.rows == 1 and tbl.cols <= 32:
        for i, v in enumerate(grid[0]):
            lvl = int(((v - mn) / span) * (len(BAR_CHARS) - 1))
            lines.append(f"[{i:02d}] {v:4d}  {BAR_CHARS[lvl] * max(1, lvl + 1)}")
        return "\n".join(lines)
    show_cols = min(tbl.cols, 12)
    lines.append("R\\C  " + " ".join(f"C{c:02d}" for c in range(show_cols)) + (" ..." if tbl.cols > show_cols else ""))
    for r in range(min(tbl.rows, 24)):
        cells = [f"{grid[r][c]:3d}{HEAT_CHARS[int(((grid[r][c] - mn) / span) * (len(HEAT_CHARS) - 1))]}" for c in range(show_cols)]
        lines.append(f"R{r:02d}  " + " ".join(cells) + (" ..." if tbl.cols > show_cols else ""))
    return "\n".join(lines)
