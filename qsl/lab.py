"""A lab file: the VM, which device sits on which QNX serial port, faults, and an optional test.

    [vm]
    image = "~/qnx-vm"          # directory made by mkqnximage --type=qemu (output/ifs.bin …)
    ssh_port = 2222

    [ports.ser2]
    device = "gps"
    rate_hz = 1
    faults = [ { at = 8, kind = "corrupt", count = 2 } ]

    [ports.ser3]
    device = "modbus"
    address = 1

    [run]
    duration = 20
    qnx = "/tmp/modbus_poll /dev/ser3 15"     # run on QNX while the devices run
    expect = ["timeouts: 0"]                   # regexes its output must match

Any key of a port other than device, faults, seed and baud is an option of the device. baud
paces what the device sends at the speed of a real 8N1 line (10 bits per byte).
"""
import os
import re
import tomllib

from .devices import make
from .faults import Faults

#: The QNX serial ports a lab can use, the QEMU device that provides each one, and how the
#: QNX driver is started for it. /dev/ser1 stays the console. ser2 is the PC's COM2, found by
#: the image's own devc-ser8250; ser3 and ser4 are extra 16550s on their own IRQs (5 and 7,
#: free on QEMU's pc machine), started by a second devc-ser8250.
PORTS = {
    "ser2": {"qemu": "com2", "iobase": 0x2F8, "irq": 3},
    "ser3": {"qemu": "isa", "iobase": 0x3E8, "irq": 5},
    "ser4": {"qemu": "isa", "iobase": 0x2E8, "irq": 7},
}


class Lab:
    def __init__(self, path):
        self.path = path
        with open(path, "rb") as f:
            raw = tomllib.load(f)
        vm = raw.get("vm", {})
        self.image = os.path.expanduser(vm.get("image", "~/qnx-vm"))
        self.ssh_port = int(vm.get("ssh_port", 2222))
        self.tcp_base = int(vm.get("tcp_base", 4555))
        self.memory = vm.get("memory", "1G")
        self.ports = {}
        for name, spec in raw.get("ports", {}).items():
            if name not in PORTS:
                raise ValueError(f"{path}: port {name!r}: one of {', '.join(PORTS)}")
            spec = dict(spec)
            kind = spec.pop("device", None)
            if not kind:
                raise ValueError(f"{path}: port {name}: device = \"…\" is missing")
            faults = spec.pop("faults", [])
            seed = spec.pop("seed", 0)
            # The line speed: bytes reach QNX no faster than a real 8N1 line (0: at once).
            baud = int(spec.pop("baud", 0))
            if kind == "replay" and "trace" in spec:
                spec["trace"] = os.path.join(os.path.dirname(os.path.abspath(path)), os.path.expanduser(spec["trace"]))
            here = os.path.dirname(os.path.abspath(path))
            self.ports[name] = {"kind": kind, "options": spec, "faults": faults, "seed": seed, "base_dir": here, "baud": baud}
            # Fail now, not when the VM is up.
            make(kind, here, **spec)
            Faults(faults, seed)
        if not self.ports:
            raise ValueError(f"{path}: no [ports.serN] section")
        run = raw.get("run", {})
        self.duration = float(run.get("duration", 30))
        self.qnx = run.get("qnx", "")
        # Multi-line: ^ and $ match at each line of the program's output.
        self.expect = [re.compile(e, re.M) for e in run.get("expect", [])]
        self.reject = [re.compile(e, re.M) for e in run.get("reject", [])]
        here = os.path.dirname(os.path.abspath(path))
        self.upload = [os.path.join(here, os.path.expanduser(u)) for u in run.get("upload", [])]

    def tcp_port(self, name):
        return self.tcp_base + list(PORTS).index(name)
