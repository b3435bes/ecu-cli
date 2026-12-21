from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

from ecu_cli.core import checksum as checksums
from ecu_cli.core.bin_io import sha256_file
from ecu_cli.core.editor import (
    apply_math,
    read_grid,
    render_heatmap,
    render_table,
    write_grid,
)
from ecu_cli.core.logger import stream_live_csv
from ecu_cli.core.xdf_gen import XdfTableSpec, generate_xdf
from ecu_cli.core.xdf_parser import (
    eval_equation,
    is_xml_xdf,
    parse_xdf_flags,
    parse_xdf_table_entries,
    read_flag,
    write_flag,
)
from ecu_cli.drivers import registry


def _pilih_bin(work_dir: Path, label: str = "file .bin") -> Path | None:
    files = sorted(work_dir.glob("*.bin"))
    if not files:
        print(f"Tidak ada file .bin di {work_dir}/")
        return None
    print(f"\nDaftar {label}:")
    for i, f in enumerate(files, start=1):
        print(f"  {i}. {f.name}")
    try:
        idx = int(input("Pilih nomor (0 untuk batal): ").strip())
        if idx == 0:
            return None
        return files[idx - 1]
    except (ValueError, IndexError):
        print("Pilihan tidak valid.")
        return None


def _pilih_xdf_xml(work_dir: Path) -> Path | None:
    files = [p for p in sorted(work_dir.glob("*.xdf")) if is_xml_xdf(p)]
    if not files:
        print(f"Tidak ada file .xdf XML terbuka di {work_dir}/")
        return None
    print("\nDaftar file .xdf XML:")
    for i, f in enumerate(files, start=1):
        print(f"  {i}. {f.name}")
    try:
        idx = int(input("Pilih nomor XDF (0 untuk batal): ").strip())
        if idx == 0:
            return None
        return files[idx - 1]
    except (ValueError, IndexError):
        print("Pilihan tidak valid.")
        return None


def _render_page(
    grid: list[list[int]],
    tbl: XdfTableSpec,
    equation: str,
    col_start: int,
    col_size: int = 5,
    row_start: int = 0,
    row_size: int = 12,
) -> str:
    total_rows = len(grid)
    total_cols = len(grid[0]) if total_rows else 0
    col_end = min(total_cols, col_start + col_size)
    row_end = min(total_rows, row_start + row_size)

    unit_str = f" [{tbl.unit}]" if tbl.unit else ""
    lines = [
        f"=== {tbl.title}{unit_str} | eq: {equation} ===",
        f"Menampilkan Baris R{row_start:02d}-R{row_end-1:02d} | Kolom C{col_start:02d}-C{col_end-1:02d} (dari {total_rows}x{total_cols})",
    ]
    header = "R\\C  " + " ".join(f"C{c:02d}".rjust(7) for c in range(col_start, col_end))
    lines.append(header)
    for r in range(row_start, row_end):
        vals = []
        for c in range(col_start, col_end):
            v = eval_equation(equation, grid[r][c])
            if abs(v) < 1000 and not float(v).is_integer():
                vals.append(f"{v:7.2f}")
            else:
                vals.append(f"{v:7.0f}")
        lines.append(f"R{r:02d}  " + " ".join(vals))
    return "\n".join(lines)


def _export_csv(
    grid: list[list[int]], tbl: XdfTableSpec, equation: str, work_dir: Path
) -> Path:
    safe_name = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in tbl.title)
    out_csv = work_dir / f"{safe_name}.csv"
    with out_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["ROW\\COL"] + [f"C{c:02d}" for c in range(len(grid[0]))])
        for r, row in enumerate(grid):
            writer.writerow([f"R{r:02d}"] + [f"{eval_equation(equation, v):.4f}".rstrip("0").rstrip(".") for v in row])
    return out_csv


def _invert_equation(equation: str, target_val: float, tbl: XdfTableSpec) -> int:
    eq = (equation or "X").strip()
    if eq.upper() == "X":
        raw = target_val
    else:
        b = eval_equation(eq, 0.0)
        a = eval_equation(eq, 1.0) - b
        if abs(a) < 1e-12:
            raw = target_val
        else:
            raw = (target_val - b) / a
    raw_int = int(round(raw))
    bits = tbl.elemsize * 8
    if tbl.signed:
        min_v, max_v = -(1 << (bits - 1)), (1 << (bits - 1)) - 1
    else:
        min_v, max_v = 0, (1 << bits) - 1
    return max(min_v, min(max_v, raw_int))


def _import_csv_scaled(
    csv_path: Path, grid: list[list[int]], tbl: XdfTableSpec, equation: str
) -> list[list[int]]:
    new_grid = [list(row) for row in grid]
    with csv_path.open("r", encoding="utf-8") as f:
        reader = list(csv.reader(f))
    for r_idx, row in enumerate(reader[1:]):
        if r_idx >= len(new_grid):
            break
        for c_idx, val in enumerate(row[1:]):
            if c_idx >= len(new_grid[0]):
                break
            s = val.strip().replace(",", ".")
            if not s:
                continue
            try:
                scaled_val = float(s)
                new_grid[r_idx][c_idx] = _invert_equation(equation, scaled_val, tbl)
            except ValueError:
                pass
    return new_grid


def _apply_raw_expr_range(
    grid: list[list[int]], expr: str, r1: int, r2: int, c1: int, c2: int
) -> list[list[int]]:
    out = [list(row) for row in grid]
    op = expr[0]
    val = float(expr[1:])
    for r in range(max(0, r1), min(len(out), r2 + 1)):
        for c in range(max(0, c1), min(len(out[0]), c2 + 1)):
            cur = out[r][c]
            if op == "+":
                out[r][c] = max(0, int(round(cur + val)))
            elif op == "-":
                out[r][c] = max(0, int(round(cur - val)))
            elif op == "*":
                out[r][c] = max(0, int(round(cur * val)))
            elif op == "=":
                out[r][c] = max(0, int(round(val)))
    return out


def _edit_and_save_table(
    data: bytearray,
    tbl: XdfTableSpec,
    active_bin: Path,
    work_dir: Path,
    equation: str = "X",
) -> Path | None:
    grid = read_grid(bytes(data), tbl)
    total_rows = len(grid)
    total_cols = len(grid[0]) if total_rows else 0
    col_start, col_size = 0, 5
    row_start, row_size = 0, 12

    while True:
        print("\n" + _render_page(grid, tbl, equation, col_start, col_size, row_start, row_size))
        print(
            "\nPerintah: [n] kanan | [p] kiri | [d] bawah | [u] atas | "
            "[e] export CSV | [i] import CSV (satuan asli) | [q] batal"
        )
        print("Edit RAW: semua (+10, *1.05, =128) | rentang (R00-R05,C00-C03,+5)")
        cmd = input("Masukkan perintah/rumus: ").strip()

        if not cmd or cmd.lower() == "q":
            return None
        elif cmd.lower() == "n":
            if col_start + col_size < total_cols:
                col_start += col_size
        elif cmd.lower() == "p":
            col_start = max(0, col_start - col_size)
        elif cmd.lower() == "d":
            if row_start + row_size < total_rows:
                row_start += row_size
        elif cmd.lower() == "u":
            row_start = max(0, row_start - row_size)
        elif cmd.lower() == "e":
            out_csv = _export_csv(grid, tbl, equation, work_dir)
            print(f"Diekspor ke: {out_csv} (bisa dibuka di Google Sheets / Excel HP)")
        elif cmd.lower() == "i":
            csv_name = input("Nama file CSV di ecu_work/ (mis. map.csv): ").strip()
            csv_path = work_dir / csv_name
            if not csv_path.exists():
                print("File CSV tidak ditemukan.")
                continue
            grid = _import_csv_scaled(csv_path, grid, tbl, equation)
            write_grid(data, tbl, grid)
            break
        elif cmd.upper().startswith("R") and "," in cmd:
            try:
                r_part, c_part, expr = [x.strip() for x in cmd.split(",", 2)]
                r_bounds = r_part.upper().replace("R", "").split("-")
                c_bounds = c_part.upper().replace("C", "").split("-")
                r1, r2 = int(r_bounds[0]), int(r_bounds[-1])
                c1, c2 = int(c_bounds[0]), int(c_bounds[-1])
                grid = _apply_raw_expr_range(grid, expr, r1, r2, c1, c2)
                write_grid(data, tbl, grid)
                break
            except Exception as exc:
                print(f"Format rentang salah: {exc}")
        elif cmd[0] in ("+", "-", "*", "="):
            grid = apply_math(grid, cmd)
            write_grid(data, tbl, grid)
            break
        else:
            print("Perintah tidak dikenali.")

    out_name = input(f"Simpan sebagai (Enter = {active_bin.stem}_mod.bin): ").strip()
    out_path = work_dir / (out_name or f"{active_bin.stem}_mod.bin")
    out_path.write_bytes(bytes(data))
    print(f"Tersimpan & aktif: {out_path}")
    return out_path


def _toggle_flag_menu(
    data: bytearray, xdf_path: Path, active_bin: Path, work_dir: Path
) -> Path | None:
    flags = parse_xdf_flags(xdf_path)
    if not flags:
        print("Tidak ada Flag ON/OFF di file XDF ini.")
        return None

    changed = False
    while True:
        print(f"\nDaftar Flag ON/OFF di {xdf_path.name}:")
        for i, f in enumerate(flags, start=1):
            state = "ON " if read_flag(bytes(data), f) else "OFF"
            print(f"  {i:2d}. [{state}] {f.title:<32} addr=0x{f.addr:04X} mask=0x{f.mask:02X}")

        idx_s = input("Pilih nomor flag untuk toggle (0 selesai): ").strip()
        if not idx_s.isdigit():
            print("Masukkan angka.")
            continue
        idx = int(idx_s)
        if idx == 0:
            break
        if 1 <= idx <= len(flags):
            flg = flags[idx - 1]
            cur = read_flag(bytes(data), flg)
            write_flag(data, flg, not cur)
            changed = True
            print(f"-> {flg.title} diubah menjadi {'OFF' if cur else 'ON'}")
        else:
            print("Nomor di luar daftar.")

    if changed:
        out_name = input(f"Simpan perubahan sebagai (Enter = {active_bin.stem}_mod.bin): ").strip()
        out_path = work_dir / (out_name or f"{active_bin.stem}_mod.bin")
        out_path.write_bytes(bytes(data))
        print(f"Tersimpan & aktif: {out_path}")
        return out_path
    return None


def interactive_menu() -> None:
    work_dir = Path("ecu_work")
    work_dir.mkdir(exist_ok=True)
    active_bin: Path | None = None
    vendor = "honda_keihin"
    port = "/dev/ttyUSB0" if sys.platform != "win32" else "COM3"

    while True:
        print("\n=== ECU CLI (Interactive) ===")
        print(f"File aktif : {active_bin if active_bin else '(belum dipilih)'}")
        print(f"Vendor     : {vendor} | Port: {port}")
        print("1. Pilih file .bin dari ecu_work/")
        print("2. Auto-generate XDF")
        print("3. Edit Map / Flag ON-OFF / Heatmap ASCII")
        print("4. Cek & Verifikasi Checksum")
        print("5. Read Dump dari ECU")
        print("6. Live Logging CSV")
        print("7. Flash ECU (dengan Flash Guard)")
        print("8. Ganti Vendor (honda_keihin / yamaha_kline)")
        print("9. Ganti Port Serial")
        print("0. Keluar")

        pilihan = input("Pilih nomor: ").strip()

        if pilihan == "1":
            terpilih = _pilih_bin(work_dir)
            if terpilih:
                active_bin = terpilih
                print(f"Aktif: {active_bin}")

        elif pilihan == "2":
            if not active_bin:
                print("Pilih file .bin dulu (nomor 1).")
                continue
            try:
                xdf_p, man_p, cnt = generate_xdf(active_bin, work_dir)
                print(f"XDF: {xdf_p} ({cnt}) | Manifest: {man_p}")
            except Exception as exc:
                print(f"Gagal generate XDF: {exc}")

        elif pilihan == "3":
            if not active_bin:
                print("Pilih file .bin dulu (nomor 1).")
                continue
            try:
                data = bytearray(active_bin.read_bytes())
                print("\n" + render_heatmap(bytes(data), width=48, rows=12))
                print("\nMode edit:")
                print("1. Hanya lihat heatmap")
                print("2. Edit area tabel manual (input alamat hex, baris, kolom)")
                print("3. Pilih tabel / constant dari file .xdf XML (dengan paging & CSV)")
                print("4. Toggle Flag ON/OFF (DTC/Sensor) dari file .xdf XML")
                mode = input("Pilih mode (1/2/3/4): ").strip()

                if mode == "2":
                    addr = int(input("Alamat awal hex (mis. 0x0000): ").strip(), 16)
                    rows = int(input("Jumlah baris (mis. 4): ").strip())
                    cols = int(input("Jumlah kolom (mis. 4): ").strip())
                    elem = int(input("Ukuran elemen byte 1/2 (default 1): ").strip() or "1")
                    signed = input("Signed? (y/n, default n): ").strip().lower() == "y"
                    tbl = XdfTableSpec(
                        title=f"Table_{addr:04X}",
                        addr=addr,
                        rows=rows,
                        cols=cols,
                        elemsize=elem,
                        signed=signed,
                    )
                    saved = _edit_and_save_table(data, tbl, active_bin, work_dir)
                    if saved:
                        active_bin = saved

                elif mode == "3":
                    xdf_path = _pilih_xdf_xml(work_dir)
                    if not xdf_path:
                        continue
                    entries = parse_xdf_table_entries(xdf_path)
                    if not entries:
                        print("Tidak ada tabel yang ditemukan di file XDF ini.")
                        continue
                    print(f"\nDaftar tabel di {xdf_path.name}:")
                    for i, e in enumerate(entries, start=1):
                        t = e.spec
                        eq_info = f"eq={e.equation}" if e.equation != "X" else "raw"
                        print(f"  {i:2d}. {t.title:<30} addr=0x{t.addr:04X} ({t.rows}x{t.cols}) {eq_info}")
                    idx_s = input("Pilih nomor tabel (0 untuk batal): ").strip()
                    if idx_s.isdigit() and 1 <= int(idx_s) <= len(entries):
                        entry = entries[int(idx_s) - 1]
                        saved = _edit_and_save_table(
                            data, entry.spec, active_bin, work_dir, equation=entry.equation
                        )
                        if saved:
                            active_bin = saved

                elif mode == "4":
                    xdf_path = _pilih_xdf_xml(work_dir)
                    if not xdf_path:
                        continue
                    saved = _toggle_flag_menu(data, xdf_path, active_bin, work_dir)
                    if saved:
                        active_bin = saved

            except Exception as exc:
                print(f"Gagal membuka editor: {exc}")

        elif pilihan == "4":
            if not active_bin:
                print("Pilih file .bin dulu (nomor 1).")
                continue
            try:
                res = checksums.verify(vendor, active_bin.read_bytes())
                print(f"ok={res.ok} algo={res.algorithm} msg={res.message}")
            except Exception as exc:
                print(f"Gagal cek checksum: {exc}")

        elif pilihan == "5":
            nama = input("Nama file output (mis. dump_ori.bin): ").strip()
            if not nama:
                print("Dibatalkan.")
                continue
            out_path = work_dir / nama
            try:
                drv = registry.get(vendor)
                print(drv.probe(port))
                out = drv.read_bin(port, out_path)
                print(f"Tersimpan: {out} ({sha256_file(out)})")
                active_bin = Path(out)
            except Exception as exc:
                print(f"Gagal read ECU: {exc}")

        elif pilihan == "6":
            nama = input("Nama file CSV (mis. live_log.csv): ").strip() or "live_log.csv"
            csv_path = work_dir / nama
            try:
                drv = registry.get(vendor)
                print(f"Mulai logging ke {csv_path} (Ctrl+C untuk berhenti)...")
                stream_live_csv(lambda: drv.read_live(port), csv_path)
            except KeyboardInterrupt:
                print("\nLogging dihentikan.")
            except Exception as exc:
                print(f"Gagal live logging: {exc}")

        elif pilihan == "7":
            if not active_bin:
                print("Pilih file .bin yang akan di-flash dulu (nomor 1).")
                continue
            ori_backup = _pilih_bin(work_dir, label="file ORIGINAL BACKUP")
            if not ori_backup or not ori_backup.exists():
                print("Dibatalkan: file backup original wajib dipilih.")
                continue
            konfirmasi = input(f"Ketik FLASH-CONFIRMED untuk flash {active_bin.name}: ").strip()
            if konfirmasi != "FLASH-CONFIRMED":
                print("Dibatalkan: konfirmasi tidak sesuai.")
                continue
            try:
                drv = registry.get(vendor)
                drv.flash_bin(port, active_bin, "FLASH-CONFIRMED")
                print("Flash selesai.")
            except Exception as exc:
                print(f"Gagal flash ECU: {exc}")

        elif pilihan == "8":
            print("1. honda_keihin\n2. yamaha_kline")
            v = input("Pilih vendor: ").strip()
            vendor = "yamaha_kline" if v == "2" else "honda_keihin"
            print(f"Vendor aktif: {vendor}")

        elif pilihan == "9":
            baru = input(f"Masukkan port serial (saat ini {port}): ").strip()
            if baru:
                port = baru
                print(f"Port aktif: {port}")

        elif pilihan == "0":
            print("Keluar.")
            break
        else:
            print("Masukkan angka 0-9.")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="ecu-cli", description="Cross-platform ECU CLI suite")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp_xdf = sub.add_parser("xdf", help="Auto-generate XDF from BIN")
    sp_xdf.add_argument("bin", type=Path)
    sp_xdf.add_argument("out_dir", type=Path, nargs="?", default=Path("ecu_work"))

    sp_cs = sub.add_parser("checksum", help="Verify BIN checksum")
    sp_cs.add_argument("vendor")
    sp_cs.add_argument("bin", type=Path)

    sp_rd = sub.add_parser("read", help="Read dump from ECU")
    sp_rd.add_argument("vendor")
    sp_rd.add_argument("port")
    sp_rd.add_argument("out", type=Path)

    sp_log = sub.add_parser("log", help="Live CSV logging")
    sp_log.add_argument("vendor")
    sp_log.add_argument("port")
    sp_log.add_argument("out", type=Path)

    sp_fl = sub.add_parser("flash", help="Flash BIN to ECU (with guard)")
    sp_fl.add_argument("vendor")
    sp_fl.add_argument("port")
    sp_fl.add_argument("bin", type=Path)
    sp_fl.add_argument("--ori-backup", type=Path, required=True)
    sp_fl.add_argument("--yes", action="store_true")

    return p


def main() -> None:
    if len(sys.argv) == 1:
        interactive_menu()
        return

    args = build_parser().parse_args()
    if args.cmd == "xdf":
        xdf_p, man_p, cnt = generate_xdf(args.bin, args.out_dir)
        print(f"XDF: {xdf_p} ({cnt}) | Manifest: {man_p}")
    elif args.cmd == "checksum":
        res = checksums.verify(args.vendor, args.bin.read_bytes())
        print(f"ok={res.ok} algo={res.algorithm} msg={res.message}")
    else:
        drv = registry.get(args.vendor)
        if args.cmd == "read":
            print(drv.probe(args.port))
            out = drv.read_bin(args.port, args.out)
            print(f"Tersimpan: {out} ({sha256_file(out)})")
        elif args.cmd == "log":
            stream_live_csv(lambda: drv.read_live(args.port), args.out)
        elif args.cmd == "flash":
            if not args.ori_backup.exists() or not args.yes:
                sys.exit("GAGAL: --ori-backup dan --yes wajib disertakan")
            drv.flash_bin(args.port, args.bin, "FLASH-CONFIRMED")


if __name__ == "__main__":
    main()
