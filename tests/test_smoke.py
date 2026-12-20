import importlib
import shutil
import subprocess
import sys


def test_import_package_and_modules():
    modules = [
        "ecu_cli",
        "ecu_cli.cli",
        "ecu_cli.core.transport",
        "ecu_cli.core.bin_io",
        "ecu_cli.core.xdf_gen",
        "ecu_cli.core.editor",
        "ecu_cli.core.checksum",
        "ecu_cli.core.logger",
        "ecu_cli.drivers.base",
        "ecu_cli.drivers.honda_keihin",
        "ecu_cli.drivers.yamaha_kline",
        "ecu_cli.drivers.registry",
    ]
    for name in modules:
        mod = importlib.import_module(name)
        assert mod is not None


def test_cli_help():
    exe = shutil.which("ecu-cli")
    cmd = [exe, "--help"] if exe else [sys.executable, "-m", "ecu_cli.cli", "--help"]
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert result.returncode == 0
    assert "usage" in result.stdout.lower() or "help" in result.stdout.lower()
