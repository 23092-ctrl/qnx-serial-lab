"""A weighing scale: the guide's example device (docs/write-a-device.md).

It streams its reading five times a second, as many industrial scales do:
    ST,GS,+0012.500kg      stable, gross weight
    US,GS,+0012.512kg      unstable: the load is still moving
and answers two commands: Z (zero: tare the current load) and P (print one reading now).
"""
from qsl.devices.base import Device


class Scale(Device):
    kind = "scale"

    @classmethod
    def options(cls):
        # load = [[time, kg], …]: what is put on the scale, and when.
        return {"load": [[3, 12.5]], "settle_s": 1.0, "rate_hz": 5}

    def __init__(self, **options):
        super().__init__(**options)
        self.zero = 0.0
        self.rx = b""
        self.reply = b""
        self.next = 0.0

    def load_at(self, now):
        """The load on the scale at `now`, and since when it has been there."""
        kg, since = 0.0, float("-inf")  # empty and settled at power-up
        for t, w in self.opts["load"]:
            if t <= now:
                kg, since = w, t
        return kg, since

    def reading(self, now):
        kg, since = self.load_at(now)
        stable = now - since >= self.opts["settle_s"]
        if not stable:
            kg += 0.012  # a moving load reads a little off
        return f"{'ST' if stable else 'US'},GS,{kg - self.zero:+09.3f}kg\r\n".encode()

    def receive(self, data, now):
        self.rx += data
        while b"\n" in self.rx:
            line, self.rx = self.rx.split(b"\n", 1)
            cmd = line.strip()
            if cmd == b"Z":
                self.zero = self.load_at(now)[0]
                self.note(now, f"zeroed at {self.zero:g} kg")
            elif cmd == b"P":
                self.reply += self.reading(now)

    def poll(self, now):
        out, self.reply = self.reply, b""
        if now >= self.next:
            self.next = max(self.next + 1 / self.opts["rate_hz"], now)
            out += self.reading(now)
        return out
