from __future__ import annotations

from dataclasses import dataclass
from typing import Callable


@dataclass
class ChecksumResult:
    ok: bool
    algorithm: str
    message: str


ChecksumFn = Callable[[bytearray], ChecksumResult]


class ChecksumRegistry:
    def __init__(self) -> None:
        self._validators: dict[str, ChecksumFn] = {}
        self._fixers: dict[str, ChecksumFn] = {}

    def register(self, key: str, validator: ChecksumFn, fixer: ChecksumFn | None = None) -> None:
        k = key.lower()
        self._validators[k] = validator
        if fixer is not None:
            self._fixers[k] = fixer

    def verify(self, key: str, data: bytes) -> ChecksumResult:
        fn = self._validators.get(key.lower())
        return fn(bytearray(data)) if fn else ChecksumResult(False, "none", f"Belum ada validator untuk '{key}'.")

    def fix(self, key: str, buf: bytearray) -> ChecksumResult:
        fn = self._fixers.get(key.lower())
        return fn(buf) if fn else ChecksumResult(False, "none", f"Belum ada fixer untuk '{key}'.")


checksums = ChecksumRegistry()
