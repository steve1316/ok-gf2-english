"""Offer Android emulators beside the PC game window, keeping the PC window the default.

ok-script lists emulators above the PC window and, once the saved pick is gone, falls back to a connected emulator. The saved PC pick names the window
handle, which changes every game restart, so a running emulator kept taking over. Its Refresh also dials every installed emulator and reads every
process's command line, so each one waited seconds. Its scan spawns the bundled adb.exe as a server that outlives the app, which the Launcher then
counts as the app still running.
"""

import atexit
from pathlib import Path
from typing import Any
from typing import Callable
from typing import Iterable
from typing import Iterator

import psutil
from adbutils._utils import _get_bin_dir

from ok import Logger
from ok.alas.emulator_windows import Emulator
from ok.alas.emulator_windows import EmulatorManager
from ok.device.DeviceManager import DeviceManager
from ok.ui.qt.shell.connection import capture_options
from ok.ui.qt.shell.run_bar import ConnectionPill

logger = Logger.get_logger(__name__)

# The Global client's package on Android.
ANDROID_PACKAGE = "com.Sunborn.SnqxExilium.Glo"

# Installed emulators are reached on the loopback address. A phone on the network is not, and is always dialled.
# Windows refuses a dial to a closed loopback port only after ~2.1s, measured per closed emulator.
LOOPBACK = "127.0.0.1:"

# The addresses an emulator's adb port listens on.
LISTEN_HOSTS = ("127.0.0.1", "0.0.0.0")

# Process names the adb server runs under.
ADB_NAMES = ("adb.exe", "adb")

_patched = False


def listening_ports() -> set[int] | None:
    """Read which local TCP ports something is listening on (~0.5ms).

    Returns:
        The set of port numbers, or None when the port table cannot be read.
    """
    try:
        return {connection.laddr.port for connection in psutil.net_connections(kind="tcp4")
                if connection.status == psutil.CONN_LISTEN and connection.laddr.ip in LISTEN_HOSTS}
    except Exception as error:
        logger.warning(f"could not read the listening ports, so emulators are dialled as usual: {error}")
        return None


def dialling_only_listening(original: Callable) -> Callable:
    """Wrap `DeviceManager.adb_connect` so an emulator's address is dialled only while its port is listening.

    Not dialling still checks adb's own device list, so an emulator adb already holds is found.

    Args:
        original: The framework's `adb_connect`.

    Returns:
        The wrapped method.
    """
    def adb_connect(self: DeviceManager, addr: str, try_connect: bool = True) -> Any:
        """Skip the dial to a loopback emulator port nothing listens on, then connect as the framework would.

        Args:
            self: The `DeviceManager`.
            addr: The `host:port` the framework dials.
            try_connect: Whether to dial at all, from the framework's caller.

        Returns:
            What the framework's `adb_connect` returns.
        """
        if try_connect and str(addr).startswith(LOOPBACK):
            ports = listening_ports()
            port = str(addr)[len(LOOPBACK):]
            if ports is not None and port.isdigit() and int(port) not in ports:
                try_connect = False
        return original(self, addr, try_connect)

    return adb_connect


def emulator_exes(processes: Iterable[psutil.Process]) -> Iterator[str]:
    """Yield the executable of every running emulator, reading a path only for a process whose name is an emulator's.

    ok-script reads every process's command line instead, ~0.5s a Refresh on psutil 6 against ~5ms for the names.

    Args:
        processes: Processes as `psutil.process_iter(["name"])` yields them.

    Yields:
        The full path of each running emulator executable.
    """
    for process in processes:
        if not Emulator.is_emulator(process.info.get("name") or ""):
            continue
        try:
            yield process.exe()
        except Exception:
            # Gone, or not ours to read - ok-script skips those too.
            continue


def running_emulators() -> Iterator[str]:
    """Stand in for `EmulatorManager.iter_running_emulator`, which ok-script's emulator discovery calls.

    Yields:
        The full path of each running emulator executable.
    """
    yield from emulator_exes(psutil.process_iter(["name"]))


def pc_first(original: Callable) -> Callable:
    """Wrap `DeviceManager.get_devices` so the PC game window is listed first and the framework's order is kept below it.

    The dropdown and `set_preferred_device(index=...)` both read this order, so they stay in step.

    Args:
        original: The framework's `get_devices`.

    Returns:
        The wrapped method.
    """
    def get_devices(self: DeviceManager) -> list[dict]:
        """List the known devices, PC window first.

        Args:
            self: The `DeviceManager`.

        Returns:
            The framework's list, stably re-sorted.
        """
        return sorted(original(self), key=lambda device: device.get("device") != "windows")

    return get_devices


def falling_back_to_pc(original: Callable) -> Callable:
    """Wrap `DeviceManager.set_preferred_device` so a missing pick falls back to the PC window instead of an emulator.

    A pick that is still listed, or one made by index from the dropdown, is left alone.

    Args:
        original: The framework's `set_preferred_device`.

    Returns:
        The wrapped method.
    """
    def set_preferred_device(self: DeviceManager, imei: str | None = None, index: int = -1) -> Any:
        """Swap a stale pick for the PC window, then set it as the framework would.

        Args:
            self: The `DeviceManager`.
            imei: The device id the caller picked, or None for the saved one.
            index: The dropdown index the caller picked, or -1 when picking by id.

        Returns:
            What the framework's `set_preferred_device` returns.
        """
        if index == -1 and (imei or self.config.get("preferred")) not in self.device_dict:
            imei = next((device["imei"] for device in self.device_dict.values() if device.get("device") == "windows"), imei)
        return original(self, imei, index)

    return set_preferred_device


def chipping_the_emulator_capture(original: Callable) -> Callable:
    """Wrap `ConnectionPill.update_from` so an emulator gets the capture chip the framework only gives the PC window.

    Args:
        original: The framework's `update_from`.

    Returns:
        The wrapped method.
    """
    def update_from(self: ConnectionPill, device_manager: DeviceManager | None):
        """Fill the pill as the framework does, then name an emulator's capture method.

        Args:
            self: The run bar's `ConnectionPill`.
            device_manager: The framework's device manager, or None before it is up.
        """
        original(self, device_manager)
        device = device_manager.get_preferred_device() if device_manager else None
        if device is None or device.get("device") != "adb":
            return
        _, index, names = capture_options(device_manager, device)
        self.capture_chip.setText(names[index])
        self.capture_chip.setVisible(True)

    return update_from


def stop_bundled_adb():
    """Kill every adb server started from the copy of adb bundled with this install.

    An adb running from anywhere else belongs to another tool, so it is left alone. This runs while the process exits, so it logs a failure rather than
    raising one.
    """
    try:
        bin_dir = Path(_get_bin_dir()).resolve()
        for proc in psutil.process_iter(["name"]):
            if proc.info.get("name") not in ADB_NAMES:
                continue
            try:
                if Path(proc.exe()).resolve().parent != bin_dir:
                    continue
                proc.kill()
                logger.info(f"stopped the bundled adb server, pid {proc.pid}")
            except psutil.Error as error:
                logger.warning(f"could not stop an adb server, pid {proc.pid}: {error}")
    except Exception as error:
        logger.warning(f"could not look for the bundled adb server: {error}")


def apply(config: dict):
    """Turn emulator support on, listing the PC window first and stopping the bundled adb server on exit.

    Args:
        config: The app config dict from `src/config.py`, mutated in place.
    """
    global _patched
    config["adb"] = {"packages": [ANDROID_PACKAGE]}
    if _patched:
        return
    DeviceManager.get_devices = pc_first(DeviceManager.get_devices)
    DeviceManager.set_preferred_device = falling_back_to_pc(DeviceManager.set_preferred_device)
    DeviceManager.adb_connect = dialling_only_listening(DeviceManager.adb_connect)
    EmulatorManager.iter_running_emulator = staticmethod(running_emulators)
    ConnectionPill.update_from = chipping_the_emulator_capture(ConnectionPill.update_from)
    atexit.register(stop_bundled_adb)
    _patched = True
