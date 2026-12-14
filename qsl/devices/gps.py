"""A GPS receiver speaking NMEA 0183.

It sends $GPRMC and $GPGGA for a vehicle moving on a straight course, and answers the
MediaTek-style rate command ($PMTK220,<ms>*CS) as such receivers do: it acknowledges with
$PMTK001,220,3 and switches to the requested rate. A fix can be lost for a while
(`fix_lost`), which a real receiver reports with status V and quality 0 while it keeps talking.
"""
import math
import time as _time

from .base import Device


def checksum(body: str) -> str:
    c = 0
    for ch in body:
        c ^= ord(ch)
    return f"{c:02X}"


def sentence(body: str) -> bytes:
    return f"${body}*{checksum(body)}\r\n".encode()


def _dm(value: float, lat: bool) -> str:
    """Degrees as NMEA ddmm.mmmm,H."""
    hemi = ("N" if value >= 0 else "S") if lat else ("E" if value >= 0 else "W")
    v = abs(value)
    d = int(v)
    m = (v - d) * 60
    return f"{d:02d}{m:07.4f},{hemi}" if lat else f"{d:03d}{m:07.4f},{hemi}"


class Gps(Device):
    kind = "gps"

    @classmethod
    def options(cls):
        # A utility truck in Waterloo, Ontario, heading north at 50 km/h;
        # fix_lost = [[start, end], …] in seconds.
        return {"lat": 43.4643, "lon": -80.5204, "speed_ms": 13.9, "course": 0.0, "rate_hz": 1.0, "fix_lost": []}

    def __init__(self, **options):
        super().__init__(**options)
        self.rate = float(self.opts["rate_hz"])
        self.next_fix = 0.0
        self.rx = b""
        self.reply = b""

    def receive(self, data, now):
        self.rx += data
        while b"\n" in self.rx:
            line, self.rx = self.rx.split(b"\n", 1)
            line = line.strip().decode("ascii", "replace")
            if not (line.startswith("$") and "*" in line):
                continue
            body, cs = line[1:].split("*", 1)
            if cs[:2].upper() != checksum(body):
                self.note(now, f"command with a bad checksum ignored: {line}")
                continue
            if body.startswith("PMTK220,"):
                try:
                    ms = int(body.split(",")[1])
                except ValueError:
                    continue
                if 100 <= ms <= 10000:
                    self.rate = 1000 / ms
                    self.reply += sentence("PMTK001,220,3")  # 3: command succeeded
                    self.note(now, f"rate set to {self.rate:g} Hz by {line}")

    def fix(self, now):
        return not any(a <= now < b for a, b in self.opts["fix_lost"])

    def poll(self, now):
        out, self.reply = self.reply, b""
        if now < self.next_fix:
            return out
        self.next_fix = max(self.next_fix + 1 / self.rate, now)
        dist = self.opts["speed_ms"] * now
        course = math.radians(self.opts["course"])
        lat = self.opts["lat"] + dist * math.cos(course) / 111_320
        lon = self.opts["lon"] + dist * math.sin(course) / (111_320 * math.cos(math.radians(self.opts["lat"])))
        ok = self.fix(now)
        utc = _time.gmtime()
        hms = _time.strftime("%H%M%S", utc) + f".{int((_time.time() % 1) * 100):02d}"
        date = _time.strftime("%d%m%y", utc)
        knots = self.opts["speed_ms"] * 1.943844
        rmc = sentence(f"GPRMC,{hms},{'A' if ok else 'V'},{_dm(lat, True)},{_dm(lon, False)},"
                       f"{knots:.1f},{self.opts['course']:.1f},{date},,,{'A' if ok else 'N'}")
        gga = sentence(f"GPGGA,{hms},{_dm(lat, True)},{_dm(lon, False)},{1 if ok else 0},"
                       f"{9 if ok else 0:02d},0.9,0.5,M,22.0,M,,")
        return out + rmc + gga
