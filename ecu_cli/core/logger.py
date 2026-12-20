from __future__ import annotations

import csv
import time
from pathlib import Path
from typing import Callable

from ecu_cli.drivers.base import LiveFrame


def stream_live_csv(poll_fn: Callable[[], LiveFrame], out_csv: Path, seconds: int = 30, interval_s: float = 0.2) -> Path:
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + seconds
    with out_csv.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["timestamp", "rpm", "tps", "ect_c", "vbatt", "afr"])
        while time.monotonic() < deadline:
            fr = poll_fn()
            w.writerow([f"{fr.ts:.3f}", fr.rpm, fr.tps, fr.ect_c, fr.vbatt, fr.afr])
            print(f"\rRPM={fr.rpm:6.0f} TPS={fr.tps:5.1f}% ECT={fr.ect_c:5.1f}C V={fr.vbatt:4.1f}V AFR={fr.afr:4.1f}", end="", flush=True)
            time.sleep(interval_s)
    print(f"\nLog tersimpan: {out_csv}")
    return out_csv
