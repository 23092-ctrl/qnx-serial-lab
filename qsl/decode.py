"""Reads a trace back as protocol messages: what `qsl show` and `qsl watch` print.

Bytes in a trace arrive in chunks of any size; this reassembles them per port and direction
into NMEA sentences (checksum verified), Modbus RTU frames (CRC verified, decoded), or lines
of text, and shows the faults where they happened.
"""
import json

from .devices.modbus import crc16

FN = {3: "read holding registers", 6: "write register"}
EXC = {1: "illegal function", 2: "illegal address", 3: "illegal value"}


def _nmea(line):
    raw = line.strip()
    s = raw.decode("ascii", "replace")
    if not (raw.startswith(b"$") and b"*" in raw):
        return f"text   {s!r}"
    body, cs = raw[1:].split(b"*", 1)
    c = 0
    for x in body:  # on the bytes: a flipped bit can leave a non-ASCII byte
        c ^= x
    ok = cs[:2].decode("ascii", "replace").upper() == f"{c:02X}"
    return f"NMEA   {s}" + ("" if ok else f"   ✗ BAD CHECKSUM (computed {c:02X})")


class Stream:
    """Reassembles one direction of one port."""

    def __init__(self, port, direction, kind):
        self.port, self.direction, self.kind = port, direction, kind
        self.buf = b""
        self.t = 0.0

    def feed(self, t, data):
        if not self.buf:
            self.t = t
        self.buf += data
        out = []
        if self.kind == "modbus":
            out += self._modbus()
        else:
            while b"\n" in self.buf:
                line, self.buf = self.buf.split(b"\n", 1)
                if line.strip():
                    out.append((self.t, _nmea(line)))
                self.t = t
        return out

    def _length(self, b):
        """Length of the frame at the start of b, from its function code, or None."""
        if len(b) < 2:
            return None
        fn = b[1]
        if self.direction == "qnx>dev":
            return 8
        if fn & 0x80:
            return 5
        if fn == 3:
            return 5 + b[2] if len(b) > 2 and b[2] <= 250 else None
        if fn == 6:
            return 8
        return None

    def _valid(self, b):
        n = self._length(b)
        return n if n and len(b) >= n and crc16(b[:n - 2]) == b[n - 2] | b[n - 1] << 8 else None

    def _modbus(self):
        out = []
        request = self.direction == "qnx>dev"
        while len(self.buf) >= 5:
            n = self._valid(self.buf)
            if n:
                frame, self.buf = self.buf[:n], self.buf[n:]
                out.append((self.t, "Modbus " + self._describe(frame, request)))
                continue
            want = self._length(self.buf)
            if want and len(self.buf) < want:
                break  # the rest of the frame has not arrived yet
            # Garbled: skip to the next offset where a valid frame starts, if it has arrived.
            k = next((k for k in range(1, len(self.buf) - 4) if self._valid(self.buf[k:])), None)
            if k is None:
                # No valid frame after it: the garbled one is as long as its header says.
                k = want if want and want <= len(self.buf) else len(self.buf)
            out.append((self.t, f"Modbus {self.buf[:k].hex(' ')}   ✗ BAD CRC / garbled ({k} bytes)"))
            self.buf = self.buf[k:]
        return out

    @staticmethod
    def _describe(f, request):
        addr, fn = f[0], f[1]
        if request:
            a, v = f[2] << 8 | f[3], f[4] << 8 | f[5]
            if fn == 3:
                return f"→ slave {addr}: read {v} register(s) from {a}"
            if fn == 6:
                return f"→ slave {addr}: write {v} to register {a}"
            return f"→ slave {addr}: function {fn}"
        if fn & 0x80:
            return f"← slave {addr}: exception {f[2]} ({EXC.get(f[2], '?')}) to function {fn & 0x7F}"
        if fn == 3:
            regs = [f[3 + 2 * k] << 8 | f[4 + 2 * k] for k in range(f[2] // 2)]
            return f"← slave {addr}: registers {regs}"
        return f"← slave {addr}: {FN.get(fn, f'function {fn}')} ok"


def guess_kind(records, port):
    """modbus if the port's traffic decodes as RTU frames, else line-based (NMEA, text)."""
    data = b"".join(bytes.fromhex(r["hex"]) for r in records[:200] if r["port"] == port and r["dir"] == "qnx>dev")
    return "modbus" if len(data) >= 8 and crc16(data[:6]) == data[6] | data[7] << 8 else "lines"


class Decoder:
    """Decodes trace records one at a time (qsl watch) or all at once (qsl show)."""

    def __init__(self, kinds):
        self.kinds = kinds  # port → "modbus" or "lines"
        self.streams = {}

    def feed(self, r):
        if r["dir"] == "fault":
            return [(r["t"], r["port"], "fault", r.get("note", ""))]
        key = (r["port"], r["dir"])
        if key not in self.streams:
            self.streams[key] = Stream(r["port"], r["dir"], self.kinds.get(r["port"], "lines"))
        return [(t, r["port"], r["dir"], text) for t, text in self.streams[key].feed(r["t"], bytes.fromhex(r["hex"]))]


def decode(records, ports=None):
    """(t, port, direction, text) for every message and fault in `records`, in time order."""
    records = [r for r in records if not ports or r["port"] in ports]
    d = Decoder({p: guess_kind(records, p) for p in {r["port"] for r in records}})
    return sorted((x for r in records for x in d.feed(r)), key=lambda x: x[0])


def fmt(t, port, direction, text):
    arrow = {"qnx>dev": "QNX → dev", "dev>qnx": "dev → QNX", "fault": "  FAULT  "}[direction]
    return f"{t:8.3f}  {port}  {arrow}  {text}"


def load(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]
