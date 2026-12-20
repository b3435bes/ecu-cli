from __future__ import annotations

from ecu_cli.drivers.base import EcuDriver
from ecu_cli.drivers.honda_keihin import HondaKeihinDriver
from ecu_cli.drivers.yamaha_kline import YamahaKlineDriver


class DriverRegistry:
    def __init__(self) -> None:
        self._drivers: dict[str, EcuDriver] = {}

    def register(self, driver: EcuDriver) -> None:
        for v in driver.vendors:
            self._drivers[v.lower()] = driver
        self._drivers[driver.name.lower()] = driver

    def get(self, vendor_or_name: str) -> EcuDriver:
        key = vendor_or_name.lower()
        if key not in self._drivers:
            raise KeyError(f"Driver '{vendor_or_name}' belum terdaftar.")
        return self._drivers[key]

    def vendors(self) -> list[str]:
        seen: list[str] = []
        for drv in self._drivers.values():
            for v in drv.vendors:
                if v not in seen:
                    seen.append(v)
        return sorted(seen)


registry = DriverRegistry()
registry.register(HondaKeihinDriver())
registry.register(YamahaKlineDriver())
