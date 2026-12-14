"""What every simulated device implements.

A device sits on the host end of one QNX serial port. The link calls `receive()` with the bytes
the QNX program wrote, and `poll()` regularly, at least every 10 ms, to collect what the device
sends back. Time is in seconds since the lab started, so a device never reads the clock itself
and a test can drive it with any timeline.
"""


class Device:
    #: Name used in lab files: device = "gps".
    kind = "device"

    def __init__(self, **options):
        unknown = set(options) - set(self.options())
        if unknown:
            raise ValueError(f"{self.kind}: unknown option(s) {', '.join(sorted(unknown))}")
        self.opts = {**self.options(), **options}
        #: Lines for the lab summary: "acknowledged PMTK220", "3 requests with a bad CRC".
        self.events = []

    @classmethod
    def options(cls):
        """Options and their defaults, as written in a lab file."""
        return {}

    def receive(self, data: bytes, now: float) -> None:
        """Bytes written by the QNX program."""

    def poll(self, now: float) -> bytes:
        """Bytes to send to the QNX program now (b"" for none)."""
        return b""

    def note(self, now: float, text: str) -> None:
        self.events.append((now, text))
