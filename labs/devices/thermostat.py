"""An example of a device of your own: a thermostat with a line-based ASCII protocol.

    > TEMP?        < TEMP 21.4
    > SET 25.0     < OK
    > anything     < ERR

Use it in a lab with device = "devices/thermostat.py:Thermostat".
"""
from qsl.devices.base import Device


class Thermostat(Device):
    kind = "thermostat"

    @classmethod
    def options(cls):
        return {"start": 21.0, "heat_per_s": 0.2}

    def __init__(self, **options):
        super().__init__(**options)
        self.temp = float(self.opts["start"])
        self.target = self.temp
        self.rx = b""
        self.out = b""
        self.last = 0.0

    def receive(self, data, now):
        self.rx += data
        while b"\r" in self.rx or b"\n" in self.rx:
            cut = min(i for i in (self.rx.find(b"\r"), self.rx.find(b"\n")) if i >= 0)
            line, self.rx = self.rx[:cut].strip().decode(errors="replace"), self.rx[cut + 1:]
            if not line:
                continue
            if line == "TEMP?":
                self.out += f"TEMP {self.temp:.1f}\r\n".encode()
            elif line.startswith("SET "):
                try:
                    self.target = float(line[4:])
                    self.out += b"OK\r\n"
                    self.note(now, f"target set to {self.target:g}")
                except ValueError:
                    self.out += b"ERR\r\n"
            else:
                self.out += b"ERR\r\n"

    def poll(self, now):
        # The temperature moves toward the target at heat_per_s.
        step = self.opts["heat_per_s"] * (now - self.last)
        self.last = now
        self.temp += max(-step, min(step, self.target - self.temp))
        out, self.out = self.out, b""
        return out
