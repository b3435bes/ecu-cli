from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

ProgressCb = Callable[[str, int, int], None]


@dataclass
class LiveFrame:
    ts: float
    rpm: float
    tps: float
    ect_c: float
    vbatt: float
    afr: float


class EcuDriver(ABC):
    name: str = "base"
    vendors: tuple[str, ...] = ()
    expected_size: int | None = None

    @abstractmethod
    def probe(self, port: str) -> str: ...

    @abstractmethod
    def read_bin(self, port: str, out_path: Path, progress: ProgressCb | None = None) -> Path: ...

    @abstractmethod
    def flash_bin(self, port: str, bin_path: Path, confirm_token: str, progress: ProgressCb | None = None) -> None: ...

    @abstractmethod
    def read_live(self, port: str) -> LiveFrame: ...
