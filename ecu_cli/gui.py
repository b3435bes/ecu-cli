from __future__ import annotations

import csv
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from ecu_cli.core.editor import read_grid, write_grid
from ecu_cli.core.xdf_gen import XdfTableSpec
from ecu_cli.core.xdf_parser import (
    XdfFlagSpec,
    XdfTableEntry,
    eval_equation,
    is_xml_xdf,
    parse_xdf_flags,
    parse_xdf_table_entries,
    read_flag,
    write_flag,
)


def _invert_equation(equation: str, target_val: float, tbl: XdfTableSpec) -> int:
    eq = (equation or "X").strip()
    if eq.upper() == "X":
        raw = target_val
    else:
        b = eval_equation(eq, 0.0)
        a = eval_equation(eq, 1.0) - b
        raw = target_val if abs(a) < 1e-12 else (target_val - b) / a
    raw_int = int(round(raw))
    bits = tbl.elemsize * 8
    if tbl.signed:
        min_v, max_v = -(1 << (bits - 1)), (1 << (bits - 1)) - 1
    else:
        min_v, max_v = 0, (1 << bits) - 1
    return max(min_v, min(max_v, raw_int))


def _heat_color(val: float, v_min: float, v_max: float) -> str:
    if v_max <= v_min:
        return "#e8f0fe"
    ratio = max(0.0, min(1.0, (val - v_min) / (v_max - v_min)))
    # Biru muda -> Hijau muda -> Kuning -> Merah muda
    if ratio < 0.5:
        r = int(200 + 55 * (ratio * 2))
        g = int(230 + 25 * (ratio * 2))
        b = int(255 - 80 * (ratio * 2))
    else:
        t = (ratio - 0.5) * 2
        r = 255
        g = int(255 - 95 * t)
        b = int(175 - 55 * t)
    return f"#{r:02x}{g:02x}{b:02x}"


class EcuGuiApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("ECU CLI Suite - X11 UI")
        self.geometry("1100x700")

        self.work_dir = Path("ecu_work")
        self.work_dir.mkdir(exist_ok=True)

        self.bin_path: Path | None = None
        self.xdf_path: Path | None = None
        self.bin_data: bytearray | None = None

        self.entries: list[XdfTableEntry] = []
        self.flags: list[XdfFlagSpec] = []
        self.active_entry: XdfTableEntry | None = None
        self.grid_vars: list[list[tk.StringVar]] = []
        self.grid_widgets: list[list[tk.Entry]] = []

        self._build_ui()
        self._refresh_file_lists()

    def _build_ui(self) -> None:
        top = ttk.Frame(self, padding=6)
        top.pack(fill=tk.X)

        ttk.Label(top, text="BIN:").pack(side=tk.LEFT)
        self.bin_combo = ttk.Combobox(top, state="readonly", width=32)
        self.bin_combo.pack(side=tk.LEFT, padx=4)
        self.bin_combo.bind("<<ComboboxSelected>>", self._on_bin_selected)

        ttk.Label(top, text="XDF XML:").pack(side=tk.LEFT, padx=(10, 0))
        self.xdf_combo = ttk.Combobox(top, state="readonly", width=32)
        self.xdf_combo.pack(side=tk.LEFT, padx=4)
        self.xdf_combo.bind("<<ComboboxSelected>>", self._on_xdf_selected)

        ttk.Button(top, text="Refresh", command=self._refresh_file_lists).pack(side=tk.LEFT, padx=4)
        ttk.Button(top, text="Simpan BIN", command=self._save_bin).pack(side=tk.RIGHT, padx=4)

        paned = ttk.PanedWindow(self, orient=tk.HORIZONTAL)
        paned.pack(fill=tk.BOTH, expand=True, padx=6, pady=6)

        # Panel Kiri: Daftar Tabel & Flag
        left = ttk.Notebook(paned)
        paned.add(left, weight=1)

        tbl_tab = ttk.Frame(left)
        left.add(tbl_tab, text="Tabel & Constant")
        self.tbl_list = tk.Listbox(tbl_tab, exportselection=False, width=32)
        self.tbl_list.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sb_tbl = ttk.Scrollbar(tbl_tab, orient=tk.VERTICAL, command=self.tbl_list.yview)
        sb_tbl.pack(side=tk.RIGHT, fill=tk.Y)
        self.tbl_list.configure(yscrollcommand=sb_tbl.set)
        self.tbl_list.bind("<<ListboxSelect>>", self._on_table_selected)

        flg_tab = ttk.Frame(left)
        left.add(flg_tab, text="Flags (ON/OFF)")
        self.flg_canvas = tk.Canvas(flg_tab)
        sb_flg = ttk.Scrollbar(flg_tab, orient=tk.VERTICAL, command=self.flg_canvas.yview)
        self.flg_inner = ttk.Frame(self.flg_canvas)
        self.flg_inner.bind(
            "<Configure>", lambda e: self.flg_canvas.configure(scrollregion=self.flg_canvas.bbox("all"))
        )
        self.flg_canvas.create_window((0, 0), window=self.flg_inner, anchor="nw")
        self.flg_canvas.configure(yscrollcommand=sb_flg.set)
        self.flg_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sb_flg.pack(side=tk.RIGHT, fill=tk.Y)

        # Panel Kanan: Grid Editor
        right = ttk.Frame(paned)
        paned.add(right, weight=3)

        toolbar = ttk.Frame(right, padding=4)
        toolbar.pack(fill=tk.X)

        self.info_lbl = ttk.Label(toolbar, text="Pilih file BIN, XDF, lalu tabel.")
        self.info_lbl.pack(side=tk.LEFT, padx=4)

        ttk.Button(toolbar, text="Apply Math", command=self._apply_math_dialog).pack(side=tk.RIGHT, padx=2)
        ttk.Button(toolbar, text="Apply Edit Sel", command=self._apply_cells_to_bin).pack(side=tk.RIGHT, padx=2)
        ttk.Button(toolbar, text="Import CSV", command=self._import_csv).pack(side=tk.RIGHT, padx=2)
        ttk.Button(toolbar, text="Export CSV", command=self._export_csv).pack(side=tk.RIGHT, padx=2)

        grid_container = ttk.Frame(right)
        grid_container.pack(fill=tk.BOTH, expand=True)

        self.canvas = tk.Canvas(grid_container, bg="#ffffff")
        self.v_scroll = ttk.Scrollbar(grid_container, orient=tk.VERTICAL, command=self.canvas.yview)
        self.h_scroll = ttk.Scrollbar(grid_container, orient=tk.HORIZONTAL, command=self.canvas.xview)
        self.grid_frame = ttk.Frame(self.canvas)

        self.grid_frame.bind(
            "<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        )
        self.canvas.create_window((0, 0), window=self.grid_frame, anchor="nw")
        self.canvas.configure(yscrollcommand=self.v_scroll.set, xscrollcommand=self.h_scroll.set)

        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.v_scroll.grid(row=0, column=1, sticky="ns")
        self.h_scroll.grid(row=1, column=0, sticky="ew")
        grid_container.rowconfigure(0, weight=1)
        grid_container.columnconfigure(0, weight=1)

    def _refresh_file_lists(self) -> None:
        bins = [p.name for p in sorted(self.work_dir.glob("*.bin"))]
        xdfs = [p.name for p in sorted(self.work_dir.glob("*.xdf")) if is_xml_xdf(p)]
        self.bin_combo["values"] = bins
        self.xdf_combo["values"] = xdfs
        if bins and not self.bin_combo.get():
            self.bin_combo.current(0)
            self._on_bin_selected(None)
        if xdfs and not self.xdf_combo.get():
            self.xdf_combo.current(0)
            self._on_xdf_selected(None)

    def _on_bin_selected(self, _event) -> None:
        name = self.bin_combo.get()
        if not name:
            return
        self.bin_path = self.work_dir / name
        self.bin_data = bytearray(self.bin_path.read_bytes())
        self._rebuild_flags_ui()
        if self.active_entry:
            self._render_table(self.active_entry)

    def _on_xdf_selected(self, _event) -> None:
        name = self.xdf_combo.get()
        if not name:
            return
        self.xdf_path = self.work_dir / name
        self.entries = parse_xdf_table_entries(self.xdf_path)
        self.flags = parse_xdf_flags(self.xdf_path)

        self.tbl_list.delete(0, tk.END)
        for e in self.entries:
            self.tbl_list.insert(tk.END, f"{e.spec.title} ({e.spec.rows}x{e.spec.cols})")
        self._rebuild_flags_ui()

    def _rebuild_flags_ui(self) -> None:
        for w in self.flg_inner.winfo_children():
            w.destroy()
        if not self.bin_data or not self.flags:
            return
        for flg in self.flags:
            var = tk.BooleanVar(value=read_flag(bytes(self.bin_data), flg))

            def _toggle(f=flg, v=var):
                if self.bin_data is not None:
                    write_flag(self.bin_data, f, v.get())

            chk = ttk.Checkbutton(
                self.flg_inner,
                text=f"{flg.title} (0x{flg.addr:04X})",
                variable=var,
                command=_toggle,
            )
            chk.pack(anchor="w", padx=6, pady=2)

    def _on_table_selected(self, _event) -> None:
        sel = self.tbl_list.curselection()
        if not sel or self.bin_data is None:
            return
        self.active_entry = self.entries[sel[0]]
        self._render_table(self.active_entry)

    def _render_table(self, entry: XdfTableEntry) -> None:
        for w in self.grid_frame.winfo_children():
            w.destroy()
        self.grid_vars.clear()
        self.grid_widgets.clear()

        if self.bin_data is None:
            return

        spec = entry.spec
        grid_raw = read_grid(bytes(self.bin_data), spec)
        scaled = [[eval_equation(entry.equation, v) for v in row] for row in grid_raw]
        flat = [v for row in scaled for v in row]
        v_min, v_max = (min(flat), max(flat)) if flat else (0.0, 1.0)

        unit_str = f" [{spec.unit}]" if spec.unit else ""
        self.info_lbl.config(
            text=f"{spec.title}{unit_str} | addr=0x{spec.addr:04X} | eq={entry.equation} | {spec.rows}x{spec.cols}"
        )

        ttk.Label(self.grid_frame, text="R\\C", width=6, anchor="center").grid(row=0, column=0, padx=1, pady=1)
        for c in range(spec.cols):
            ttk.Label(self.grid_frame, text=f"C{c:02d}", width=7, anchor="center").grid(row=0, column=c + 1, padx=1, pady=1)

        for r in range(spec.rows):
            ttk.Label(self.grid_frame, text=f"R{r:02d}", width=6, anchor="center").grid(row=r + 1, column=0, padx=1, pady=1)
            row_vars: list[tk.StringVar] = []
            row_widgets: list[tk.Entry] = []
            for c in range(spec.cols):
                val = scaled[r][c]
                txt = f"{val:.2f}" if abs(val) < 1000 and not float(val).is_integer() else f"{val:.0f}"
                var = tk.StringVar(value=txt)
                bg = _heat_color(val, v_min, v_max)
                ent = tk.Entry(self.grid_frame, textvariable=var, width=7, justify="right", bg=bg, relief="solid", bd=1)
                ent.grid(row=r + 1, column=c + 1, padx=1, pady=1)
                row_vars.append(var)
                row_widgets.append(ent)
            self.grid_vars.append(row_vars)
            self.grid_widgets.append(row_widgets)

    def _apply_cells_to_bin(self) -> None:
        if not self.active_entry or self.bin_data is None:
            return
        spec = self.active_entry.spec
        eq = self.active_entry.equation
        new_raw = read_grid(bytes(self.bin_data), spec)
        for r in range(len(self.grid_vars)):
            for c in range(len(self.grid_vars[r])):
                s = self.grid_vars[r][c].get().strip().replace(",", ".")
                try:
                    new_raw[r][c] = _invert_equation(eq, float(s), spec)
                except ValueError:
                    pass
        write_grid(self.bin_data, spec, new_raw)
        self._render_table(self.active_entry)
        messagebox.showinfo("Sukses", "Perubahan sel sudah diterapkan ke buffer BIN.")

    def _apply_math_dialog(self) -> None:
        if not self.active_entry or self.bin_data is None:
            return
        expr = simpledialog.askstring(
            "Apply Math (Satuan Asli)",
            "Masukkan rumus untuk seluruh tabel (mis. +0.1, -0.05, *1.05, =3.5):",
            parent=self,
        )
        if not expr:
            return
        op = expr.strip()[0]
        try:
            k = float(expr.strip()[1:].replace(",", "."))
        except ValueError:
            messagebox.showerror("Error", "Format rumus tidak valid.")
            return

        spec = self.active_entry.spec
        eq = self.active_entry.equation
        raw_grid = read_grid(bytes(self.bin_data), spec)
        for r in range(len(raw_grid)):
            for c in range(len(raw_grid[r])):
                cur = eval_equation(eq, raw_grid[r][c])
                if op == "+":
                    nxt = cur + k
                elif op == "-":
                    nxt = cur - k
                elif op == "*":
                    nxt = cur * k
                elif op == "=":
                    nxt = k
                else:
                    return
                raw_grid[r][c] = _invert_equation(eq, nxt, spec)
        write_grid(self.bin_data, spec, raw_grid)
        self._render_table(self.active_entry)

    def _export_csv(self) -> None:
        if not self.active_entry or self.bin_data is None:
            return
        spec = self.active_entry.spec
        eq = self.active_entry.equation
        raw_grid = read_grid(bytes(self.bin_data), spec)
        safe = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in spec.title)
        out = filedialog.asksaveasfilename(
            initialdir=self.work_dir,
            initialfile=f"{safe}.csv",
            defaultextension=".csv",
            filetypes=[("CSV Files", "*.csv")],
        )
        if not out:
            return
        with Path(out).open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["ROW\\COL"] + [f"C{c:02d}" for c in range(spec.cols)])
            for r, row in enumerate(raw_grid):
                w.writerow([f"R{r:02d}"] + [f"{eval_equation(eq, v):.4f}".rstrip("0").rstrip(".") for v in row])
        messagebox.showinfo("Export CSV", f"Tersimpan di:\n{out}")

    def _import_csv(self) -> None:
        if not self.active_entry or self.bin_data is None:
            return
        path = filedialog.askopenfilename(
            initialdir=self.work_dir, filetypes=[("CSV Files", "*.csv")]
        )
        if not path:
            return
        spec = self.active_entry.spec
        eq = self.active_entry.equation
        raw_grid = read_grid(bytes(self.bin_data), spec)
        with Path(path).open("r", encoding="utf-8") as f:
            rows = list(csv.reader(f))
        for r_idx, row in enumerate(rows[1:]):
            if r_idx >= len(raw_grid):
                break
            for c_idx, val in enumerate(row[1:]):
                if c_idx >= len(raw_grid[0]):
                    break
                s = val.strip().replace(",", ".")
                if not s:
                    continue
                try:
                    raw_grid[r_idx][c_idx] = _invert_equation(eq, float(s), spec)
                except ValueError:
                    pass
        write_grid(self.bin_data, spec, raw_grid)
        self._render_table(self.active_entry)
        messagebox.showinfo("Import CSV", "CSV berhasil diimpor dan dikonversi ke RAW.")

    def _save_bin(self) -> None:
        if self.bin_data is None or not self.bin_path:
            return
        out = filedialog.asksaveasfilename(
            initialdir=self.work_dir,
            initialfile=f"{self.bin_path.stem}_mod.bin",
            defaultextension=".bin",
            filetypes=[("BIN Files", "*.bin")],
        )
        if not out:
            return
        Path(out).write_bytes(bytes(self.bin_data))
        messagebox.showinfo("Simpan BIN", f"File berhasil disimpan:\n{out}")


def main() -> None:
    app = EcuGuiApp()
    app.mainloop()


if __name__ == "__main__":
    main()
