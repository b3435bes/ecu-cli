from __future__ import annotations

import argparse
import sys
from pathlib import Path

from ecu_cli.core.bin_io import diff_bins, ensure_workspace, export_bin, prepare_bin_session, save_snapshot, sha256_file, undo_snapshot
from ecu_cli.core.checksum import checksums
from ecu_cli.core.editor import apply_math, read_grid, render_heatmap, render_table, write_grid
from ecu_cli.core.logger import stream_live_csv
from ecu_cli.core.transport import default_export_dir, list_serial_ports
from ecu_cli.core.xdf_gen import generate_xdf, parse_xdf_tables
from ecu_cli.drivers.registry import registry


def scan_bins(dirs: list[Path]) -> list[Path]:
    found: dict[Path, Path] = {}
    for d in dirs:
        if d.exists():
            for p in d.rglob("*.bin"):
                if p.is_file():
                    found.setdefault(p.resolve(), p)
    return sorted(found.values(), key=lambda p: str(p).lower())


def interactive_menu(work_root: Path, scan_dirs: list[Path]) -> None:
    dirs = ensure_workspace(work_root)
    bins = scan_bins(scan_dirs + [dirs["ori"], dirs["revisi"]])
    if not bins:
        print("Tidak ada file .bin ditemukan. Gunakan: ecu-cli --scan <folder>")
        return
    current_bin = bins[0]
    export_dir = default_export_dir()
    while True:
        ori_path, draft_path = prepare_bin_session(work_root, current_bin)
        data = draft_path.read_bytes()
        print(f"\n=== ECU-CLI === BIN: {current_bin.name} ({len(data)}B) | EXPORT: {export_dir}")
        print("1) Pilih BIN  2) Heatmap  3) Auto-XDF  4) Edit Tabel XDF  5) Diff  6) Hash  7) Undo  8) Export  0) Keluar")
        opt = input("Pilih: ").strip()
        if opt == "0":
            break
        if opt == "1":
            for i, p in enumerate(bins, 1):
                print(f"{i:2d}) {p}")
            sel = input("Nomor: ").strip()
            if sel.isdigit() and 1 <= int(sel) <= len(bins):
                current_bin = bins[int(sel) - 1]
        elif opt == "2":
            print(render_heatmap(data))
        elif opt == "3":
            xdf_p, man_p, cnt = generate_xdf(draft_path, dirs["xdf"] / f"{current_bin.stem}_AUTO.xdf")
            print(f"XDF: {xdf_p} ({cnt}) | Manifest: {man_p}")
        elif opt == "4":
            xdf_p = Path(input("Path .xdf: ").strip()).expanduser()
            if not xdf_p.exists():
                print("XDF tidak ditemukan.")
                continue
            tables = parse_xdf_tables(xdf_p)
            for i, t in enumerate(tables, 1):
                print(f"{i:2d}) 0x{t.addr:04X} {t.rows}x{t.cols} {t.title}")
            sel = input("Pilih tabel (0 batal): ").strip()
            if sel.isdigit() and 1 <= int(sel) <= len(tables):
                tbl = tables[int(sel) - 1]
                grid = read_grid(data, tbl)
                print(render_table(grid, tbl))
                expr = input("Math (+5/-2/%5/=100): ").strip()
                if expr:
                    save_snapshot(work_root, draft_path, "math")
                    buf = bytearray(data)
                    write_grid(buf, tbl, apply_math(grid, expr))
                    draft_path.write_bytes(buf)
        elif opt == "5":
            s_ori, s_dr, diffs = diff_bins(ori_path, draft_path)
            print(f"ORI={s_ori} DRAFT={s_dr} diff={len(diffs)} byte")
        elif opt == "6":
            print("ORI  :", sha256_file(ori_path))
            print("DRAFT:", sha256_file(draft_path))
        elif opt == "7":
            print("Restore:", undo_snapshot(work_root, draft_path))
        elif opt == "8":
            out, digest = export_bin(draft_path, export_dir)
            print(f"Export: {out} ({digest})")


def build_parser() -> argparse.ArgumentParser:
    vendors = registry.vendors()
    p = argparse.ArgumentParser(prog="ecu-cli")
    p.add_argument("--work", type=Path, default=Path.home() / "ecu_work")
    p.add_argument("--scan", type=Path, action="append", default=[])
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("ports")
    sub.add_parser("menu")
    for name in ("read", "flash", "log"):
        sp = sub.add_parser(name)
        sp.add_argument("--vendor", choices=vendors, required=True)
        sp.add_argument("--port", required=True)
        if name in ("read", "log"):
            sp.add_argument("--out", type=Path, required=True)
        if name == "log":
            sp.add_argument("--seconds", type=int, default=30)
        if name == "flash":
            sp.add_argument("--bin", type=Path, required=True)
            sp.add_argument("--ori-backup", type=Path, required=True)
            sp.add_argument("--yes-i-know-the-risk", action="store_true")
    sp_x = sub.add_parser("gen-xdf")
    sp_x.add_argument("--bin", type=Path, required=True)
    sp_x.add_argument("--out", type=Path, required=True)
    sp_c = sub.add_parser("checksum")
    sp_c.add_argument("--vendor", choices=vendors, required=True)
    sp_c.add_argument("--bin", type=Path, required=True)
    return p


def main() -> None:
    args = build_parser().parse_args()
    scan_dirs = args.scan or [Path.home() / "ecu_work" / "downloads", Path.home() / "Downloads"]
    if args.cmd in (None, "menu"):
        interactive_menu(args.work.expanduser(), scan_dirs)
    elif args.cmd == "ports":
        ports = list_serial_ports()
        print("\n".join(f"{p.device} - {p.description}" for p in ports) or "Tidak ada port.")
    elif args.cmd == "gen-xdf":
        xdf_p, man_p, cnt = generate_xdf(args.bin, args.out)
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
            stream_live_csv(lambda: drv.read_live(args.port), args.out, seconds=args.seconds)
        elif args.cmd == "flash":
            if not args.ori_backup.exists() or not args.yes_i_know_the_risk:
                sys.exit("GAGAL: --ori-backup dan --yes-i-know-the-risk wajib.")
            drv.flash_bin(args.port, args.bin, "FLASH-CONFIRMED")

from pathlib import Path


def _pilih_bin(work_dir: Path) -> Path | None:
    files = sorted(work_dir.glob("*.bin"))
    if not files:
        print(f"Tidak ada file .bin di {work_dir}/")
        return None
    print("\nDaftar file .bin:")
    for i, f in enumerate(files, start=1):
        print(f"  {i}. {f.name}")
    try:
        idx = int(input("Pilih nomor file (0 untuk batal): ").strip())
        if idx == 0:
            return None
        return files[idx - 1]
    except (ValueError, IndexError):
        print("Pilihan tidak valid.")
        return None


def interactive_menu() -> None:
    work_dir = Path("ecu_work")
    work_dir.mkdir(exist_ok=True)
    active_bin: Path | None = None
    vendor = "honda_keihin"

    while True:
        print("\n=== ECU CLI ===")
        print(f"File aktif : {active_bin if active_bin else '(belum dipilih)'}")
        print(f"Vendor     : {vendor}")
        print("1. Pilih file .bin dari ecu_work/")
        print("2. Auto-generate XDF")
        print("3. Cek Checksum")
        print("4. Ganti Vendor (honda_keihin / yamaha_kline)")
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
            else:
                xdf_p, man_p, cnt = generate_xdf(active_bin, work_dir)
                print(f"XDF: {xdf_p} ({cnt}) | Manifest: {man_p}")
        elif pilihan == "3":
            if not active_bin:
                print("Pilih file .bin dulu (nomor 1).")
            else:
                res = checksums.verify(vendor, active_bin.read_bytes())
                print(f"ok={res.ok} algo={res.algorithm} msg={res.message}")
        elif pilihan == "4":
            print("1. honda_keihin\n2. yamaha_kline")
            v = input("Pilih vendor: ").strip()
            vendor = "yamaha_kline" if v == "2" else "honda_keihin"
        elif pilihan == "0":
            print("Keluar.")
            break
        else:
            print("Masukkan angka 0-4.")


from pathlib import Path
import sys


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
        print("3. Edit Map / Heatmap ASCII")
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
                from ecu_cli.core import editor

                if hasattr(editor, "run_interactive"):
                    editor.run_interactive(active_bin)
                elif hasattr(editor, "edit_bin"):
                    editor.edit_bin(active_bin)
                else:
                    print("Modul editor ditemukan, tetapi fungsi masuknya bukan run_interactive/edit_bin.")
                    print("Cek nama fungsi di ecu_cli/core/editor.py lalu sesuaikan nomor 3.")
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


if __name__ == "__main__":
    if len(sys.argv) == 1:
        interactive_menu()
    else:
        main()

