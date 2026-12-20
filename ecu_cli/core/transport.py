from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

try:
    import serial
    from serial.tools import list_ports
except ImportError:
    serial = None
    list_ports = None


@dataclass
class PortInfo:
    device: str
    description: str
    hwid: str = ""


class Transport(Protocol):
    def open(self, port: str, baudrate: int, timeout: float = 1.0) -> None: ...
    def close(self) -> None: ...
    def write(self, data: bytes) -> int: ...
    def read(self, size: int) -> bytes: ...
    def set_break(self, duration_s: float) -> None: ...


class SerialTransport:
    def __init__(self) -> None:
        self._ser = None

    def open(self, port: str, baudrate: int, timeout: float = 1.0) -> None:
        if serial is None:
            raise RuntimeError("pyserial belum terpasang.")
        self._ser = serial.Serial(port=port, baudrate=baudrate, timeout=timeout, write_timeout=timeout)

    def close(self) -> None:
        if self._ser is not None:
            try:
                self._ser.close()
            finally:
                self._ser = None

    def write(self, data: bytes) -> int:
        if self._ser is None:
            raise RuntimeError("Port belum dibuka.")
        return int(self._ser.write(data))

    def read(self, size: int) -> bytes:
        if self._ser is None:
            raise RuntimeError("Port belum dibuka.")
        return bytes(self._ser.read(size))

    def set_break(self, duration_s: float) -> None:
        if self._ser is None:
            raise RuntimeError("Port belum dibuka.")
        self._ser.break_condition = True
        try:
            import time
            time.sleep(duration_s)
        finally:
            self._ser.break_condition = False


class J2534StubTransport:
    def open(self, port: str, baudrate: int, timeout: float = 1.0) -> None:
        raise NotImplementedError("J2534 stub.")

    def close(self) -> None:
        return None

    def write(self, data: bytes) -> int:
        raise NotImplementedError("J2534 stub.")

    def read(self, size: int) -> bytes:
        raise NotImplementedError("J2534 stub.")

    def set_break(self, duration_s: float) -> None:
        raise NotImplementedError("J2534 stub.")


def list_serial_ports() -> list[PortInfo]:
    if list_ports is None:
        return []
    return [PortInfo(p.device, p.description or "", p.hwid or "") for p in list_ports.comports()]


def default_export_dir() -> Path:
    home = Path.home()
    for c in (Path("/storage/emulated/0/Download"), home / "Downloads", home / "ecu_work" / "export"):
        if c.exists():
            return c
    out = home / "ecu_work" / "export"
    out.mkdir(parents=True, exist_ok=True)
    return out


def is_windows() -> bool:
    return os.name == "nt"
