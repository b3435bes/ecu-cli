from __future__ import annotations

import time
from pathlib import Path

from ecu_cli.core.checksum import ChecksumResult, checksums
from ecu_cli.core.transport import SerialTransport
from ecu_cli.drivers.base import EcuDriver, LiveFrame, ProgressCb


def _verify_k41_stub(buf: bytearray) -> ChecksumResult:
    if len(buf) != 65536:
        return ChecksumResult(False, "keihin-k41", f"Ukuran tidak sesuai: {len(buf)} != 65536.")
    return ChecksumResult(True, "keihin-k41-stub", "Ukuran 64KB OK (verifikasi akhir di alat/bench).")


checksums.register("honda_keihin", _verify_k41_stub)
checksums.register("38770-k41-nc1", _verify_k41_stub)


class HondaKeihinDriver(EcuDriver):
    name = "honda_keihin_kline"
    vendors = ("honda", "keihin")
    expected_size = 65536

    def __init__(self, transport: SerialTransport | None = None) -> None:
        self.transport = transport or SerialTransport()

    def probe(self, port: str) -> str:
        return f"Honda Keihin K-Line (DLC 4-pin) @ {port} | target awal: 38770-K41-NC1"

    def read_bin(self, port: str, out_path: Path, progress: ProgressCb | None = None) -> Path:
        raise NotImplementedError("Isi state machine K-Line read Honda Keihin.")

    def flash_bin(self, port: str, bin_path: Path, confirm_token: str, progress: ProgressCb | None = None) -> None:
        if confirm_token != "FLASH-CONFIRMED":
            raise PermissionError("Token konfirmasi flash tidak valid.")
        chk = checksums.verify("honda_keihin", bin_path.read_bytes())
        if not chk.ok:
            raise ValueError(f"Checksum gagal: {chk.message}")
        raise NotImplementedError("Isi erase/write/verify Honda Keihin K-Line.")

    def read_live(self, port: str) -> LiveFrame:
        raise NotImplementedError("Isi polling PID live data Honda Keihin.")
        return LiveFrame(time.time(), 0.0, 0.0, 0.0, 0.0, 0.0)
