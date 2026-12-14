"""The simulated devices, by the name used in lab files.

A lab can also name its own device: device = "devices/thermostat.py:Thermostat", a file
(relative to the lab file) and a class derived from qsl.devices.base.Device.
"""
import importlib.util
import os

from .base import Device
from .echo import Echo
from .gps import Gps
from .modbus import Modbus
from .modem import Modem
from .replay import Replay

DEVICES = {d.kind: d for d in (Echo, Gps, Modbus, Modem, Replay)}


def load(spec, base_dir="."):
    """The class for `spec`: a built-in name, or "file.py:Class"."""
    if spec in DEVICES:
        return DEVICES[spec]
    if ":" in spec and spec.split(":")[0].endswith(".py"):
        path, name = spec.rsplit(":", 1)
        path = os.path.join(base_dir, os.path.expanduser(path))
        mod_spec = importlib.util.spec_from_file_location(f"qsl_user_{name}", path)
        if mod_spec is None or not os.path.exists(path):
            raise ValueError(f"device {spec!r}: no file {path}")
        mod = importlib.util.module_from_spec(mod_spec)
        mod_spec.loader.exec_module(mod)
        cls = getattr(mod, name, None)
        if not (isinstance(cls, type) and issubclass(cls, Device)):
            raise ValueError(f"device {spec!r}: {name} is not a qsl Device class in {path}")
        return cls
    raise ValueError(f"device {spec!r}: one of {', '.join(sorted(DEVICES))}, or file.py:Class")


def make(kind, base_dir=".", **options):
    return load(kind, base_dir)(**options)
