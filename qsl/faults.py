"""Faults injected between a device and the QNX program, on a timeline.

In a lab file, each port can list faults:

    faults = [
      { at = 8,  kind = "corrupt", count = 2 },     # flip one bit in the next 2 chunks
      { at = 16, kind = "silence", for = 2 },       # cable unplugged for 2 s
      { at = 20, kind = "noise", bytes = 16 },      # 16 random bytes on the line, once
      { at = 25, kind = "delay", for = 3, ms = 400 },  # everything 400 ms late for 3 s
      { at = 30, kind = "deaf", for = 2 },          # the device hears nothing for 2 s
    ]

The same faults work on any device, so a QNX program's error handling can be tested the same
way for a GPS, a Modbus sensor or a replayed trace. A seed makes noise and bit flips repeatable.
"""
import random

KINDS = {
    "silence": {"for"},
    "corrupt": {"count"},
    "noise": {"bytes"},
    "delay": {"for", "ms"},
    "deaf": {"for"},
}


class Faults:
    def __init__(self, faults, seed=0):
        self.items = []
        for f in faults or []:
            kind = f.get("kind")
            if kind not in KINDS:
                raise ValueError(f"fault kind {kind!r}: one of {', '.join(KINDS)}")
            missing = KINDS[kind] - set(f)
            if missing or "at" not in f:
                raise ValueError(f"fault {kind}: needs at, {', '.join(sorted(KINDS[kind]))}")
            self.items.append(dict(f, done=False))
        self.rng = random.Random(seed)
        self.corrupt_left = 0
        self.delayed = []  # (due, bytes)
        #: (time, description) of every fault applied, for the trace and the summary.
        self.applied = []

    def add(self, fault, now):
        """A fault injected by hand while the lab runs (qsl inject): it starts now."""
        f = dict(fault, at=now)
        Faults([f])  # validates
        self.items.append(dict(f, done=False))

    def _active(self, kind, now):
        return next((f for f in self.items if f["kind"] == kind and f["at"] <= now < f["at"] + f["for"]), None)

    def deaf(self, now):
        """True while the device must not hear the QNX program."""
        return self._active("deaf", now) is not None

    def outgoing(self, data: bytes, now: float) -> bytes:
        """What actually reaches the QNX program at `now` when the device sends `data`."""
        for f in self.items:
            if f["done"] or f["at"] > now:
                continue
            if f["kind"] == "corrupt":
                self.corrupt_left += f["count"]
                f["done"] = True
            elif f["kind"] == "noise":
                data = bytes(self.rng.randrange(256) for _ in range(f["bytes"])) + data
                self.applied.append((now, f"noise: {f['bytes']} random bytes"))
                f["done"] = True
            elif f["kind"] in ("silence", "delay", "deaf") and not f["done"]:
                self.applied.append((now, f"{f['kind']} for {f['for']} s" + (f" ({f['ms']} ms)" if f["kind"] == "delay" else "")))
                f["done"] = True
        if data and self._active("silence", now):
            return b""
        if data and self.corrupt_left:
            b = bytearray(data)
            k = self.rng.randrange(len(b))
            b[k] ^= 1 << self.rng.randrange(8)
            self.corrupt_left -= 1
            self.applied.append((now, f"corrupt: bit flipped in byte {k} of {len(b)}"))
            data = bytes(b)
        d = self._active("delay", now)
        if d and data:
            self.delayed.append((now + d["ms"] / 1000, data))
            data = b""
        ready = b"".join(x for t, x in self.delayed if t <= now)
        self.delayed = [(t, x) for t, x in self.delayed if t > now]
        return ready + data
