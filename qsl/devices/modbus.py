"""A Modbus RTU slave: a temperature and pressure sensor with a writable setpoint.

Holding registers:
    0  temperature in tenths of °C (21.5 °C ± 1.5, slow sine)
    1  pressure in hPa (1013 ± 4)
    2  status: 0 ok
   10  setpoint in tenths of °C, writable with function 06

Function 03 (read holding registers) and 06 (write single register) are answered; another
function gets exception 01, a register outside the map exception 02. A request with a bad CRC
or for another slave address gets no answer, as on a real bus.
"""
import math

from .base import Device


def crc16(data: bytes) -> int:
    """Modbus CRC-16: polynomial 0xA001 (reflected 0x8005), initial 0xFFFF."""
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def frame(pdu: bytes) -> bytes:
    """Adds the CRC, low byte first."""
    c = crc16(pdu)
    return pdu + bytes([c & 0xFF, c >> 8])


class Modbus(Device):
    kind = "modbus"

    @classmethod
    def options(cls):
        return {"address": 1, "reply_ms": 5}

    def __init__(self, **options):
        super().__init__(**options)
        self.buf = b""
        self.setpoint = 200
        self.pending = []  # (due, bytes)
        self.served = 0
        self.bad_crc = 0

    def register(self, n, now):
        if n == 0:
            return round(215 + 15 * math.sin(now / 10))
        if n == 1:
            return round(1013 + 4 * math.sin(now / 37))
        if n == 2:
            return 0
        if n == 10:
            return self.setpoint
        return None

    def receive(self, data, now):
        self.buf += data
        # Requests for functions 03 and 06 are 8 bytes. Resynchronise on a bad frame by
        # dropping one byte, as a slave waiting for the next silent gap would.
        while len(self.buf) >= 8:
            req = self.buf[:8]
            if crc16(req[:6]) != req[6] | (req[7] << 8):
                self.bad_crc += 1
                self.buf = self.buf[1:]
                continue
            self.buf = self.buf[8:]
            reply = self.answer(req, now)
            if reply:
                self.pending.append((now + self.opts["reply_ms"] / 1000, reply))

    def answer(self, req, now):
        addr, fn = req[0], req[1]
        if addr != self.opts["address"]:
            return None
        a, b = (req[2] << 8) | req[3], (req[4] << 8) | req[5]
        self.served += 1
        if fn == 3:
            values = [self.register(a + k, now) for k in range(b)]
            if not 1 <= b <= 125 or None in values:
                return frame(bytes([addr, 0x83, 0x02]))
            body = b"".join(v.to_bytes(2, "big") for v in values)
            return frame(bytes([addr, 3, len(body)]) + body)
        if fn == 6:
            if a != 10:
                return frame(bytes([addr, 0x86, 0x02]))
            self.setpoint = b
            self.note(now, f"setpoint written: {b / 10:g} °C")
            return frame(req[:6])  # function 06 echoes the request
        return frame(bytes([addr, fn | 0x80, 0x01]))

    def poll(self, now):
        out = b"".join(d for t, d in self.pending if t <= now)
        self.pending = [(t, d) for t, d in self.pending if t > now]
        return out
