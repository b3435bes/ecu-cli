from __future__ import annotations

import time
from pathlib import Path

from ecu_cli.core.transport import SerialTransport
from ecu_cli.drivers.base import EcuDriver, LiveFrame, ProgressCb


class YamahaKlineDriver(EcuDriver):
    name = "yamaha_kline_backdoor"
    vendors = ("yamaha",)

    def __init__(self, transport: SerialTransport | None = None) -> None:
        self.transport = transport or SerialTransport()

    def probe(self, port: str) -> str:
        return f"Yamaha K-Line/backdoor @ {port} | target awal: 2PV0"

    def read_bin(self, port: str, out_path: Path, progress: ProgressCb | None = None) -> Path:
        raise NotImplementedError("Isi sequence backdoor/read Yamaha.")

    def flash_bin(self, port: str, bin_path: Path, confirm_token: str, progress: ProgressCb | None = None) -> None:
        if confirm_token != "FLASH-CONFIRMED":
            raise PermissionError("Token konfirmasi flash tidak valid.")
        raise NotImplementedError("Isi sequence write/verify Yamaha.")

    def read_live(self, port: str) -> LiveFrame:
        raise NotImplementedError("Isi polling PID live data Yamaha.")
        return LiveFrame(time.time(), 0.0, 0.0, 0.0, 0.0, 0.0)
