"""A loopback wire: every byte the QNX program writes comes back, after an optional delay."""
from .base import Device


class Echo(Device):
    kind = "echo"

    @classmethod
    def options(cls):
        return {"delay_ms": 0}

    def __init__(self, **options):
        super().__init__(**options)
        self.pending = []  # (due time, bytes)

    def receive(self, data, now):
        self.pending.append((now + self.opts["delay_ms"] / 1000, data))

    def poll(self, now):
        out = b"".join(d for t, d in self.pending if t <= now)
        self.pending = [(t, d) for t, d in self.pending if t > now]
        return out
