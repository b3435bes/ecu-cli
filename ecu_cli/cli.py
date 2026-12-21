from __future__ import annotations

import argparse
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
                data = bytearray(active_bin.read_bytes())
                print("\n" + render_heatmap(bytes(data), width=48, rows=12))
                print("\nMode edit cepat:")
                print("1. Hanya lihat heatmap")
                print("2. Edit area tabel (input alamat hex, baris, kolom)")
                mode = input("Pilih mode (1/2): ").strip()
                if mode == "2":
                    addr = int(input("Alamat awal hex (mis. 0x0000): ").strip(), 16)
                    rows = int(input("Jumlah baris (mis. 4): ").strip())
                    cols = int(input("Jumlah kolom (mis. 4): ").strip())
                    elem = int(input("Ukuran elemen byte 1/2 (default 1): ").strip() or "1")
                    signed = input("Signed? (y/n, default n): ").strip().lower() == "y"

                    tbl = XdfTableSpec(
                        name=f"Table_{addr:04X}",
                        addr=addr,
                        rows=rows,
                        cols=cols,
                        elemsize=elem,
                        signed=signed,
                    )
                    grid = read_grid(bytes(data), tbl)
                    print("\n" + render_table(grid, tbl))

                    expr = input("Rumus edit (+10, -5, *1.05, =128, Enter batal): ").strip()
                    if expr:
                        new_grid = apply_math(grid, expr)
                        write_grid(data, tbl, new_grid)
                        out_name = input(f"Simpan sebagai (Enter = {active_bin.stem}_mod.bin): ").strip()
                        out_path = work_dir / (out_name or f"{active_bin.stem}_mod.bin")
                        out_path.write_bytes(bytes(data))
                        active_bin = out_path
                        print(f"Tersimpan & aktif: {out_path}")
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
