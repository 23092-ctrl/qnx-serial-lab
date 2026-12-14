"""Host-side tests: devices, faults and lab files, without QEMU.  python3 -m unittest -v"""
import json
import os
import tempfile
import unittest

from qsl.devices import make
from qsl.devices.gps import checksum, sentence
from qsl.devices.modbus import crc16, frame
from qsl.faults import Faults
from qsl.lab import Lab


def drain(dev, start, end, step=0.01):
    out, t = b"", start
    while t <= end:
        out += dev.poll(t)
        t += step
    return out


class Modbus(unittest.TestCase):
    def test_crc_known_vector(self):
        # Read 3 holding registers from 0 on slave 1: the frame everyone quotes, CRC 05 CB.
        self.assertEqual(frame(bytes([1, 3, 0, 0, 0, 3])).hex(), "010300000003" + "05cb")
        self.assertEqual(crc16(b"123456789"), 0x4B37)  # CRC-16/MODBUS check value

    def test_read_registers(self):
        d = make("modbus", reply_ms=0)
        d.receive(frame(bytes([1, 3, 0, 0, 0, 3])), 0.0)
        r = d.poll(0.0)
        self.assertEqual(r[:3], bytes([1, 3, 6]))
        self.assertEqual(crc16(r[:-2]), r[-2] | r[-1] << 8)
        temp, press, status = (int.from_bytes(r[3 + 2 * k:5 + 2 * k], "big") for k in range(3))
        self.assertEqual((temp, status), (215, 0))
        self.assertTrue(1009 <= press <= 1017)

    def test_write_setpoint_echoes_and_reads_back(self):
        d = make("modbus", reply_ms=0)
        req = frame(bytes([1, 6, 0, 10, 0, 250]))
        d.receive(req, 0.0)
        self.assertEqual(d.poll(0.0), req)
        d.receive(frame(bytes([1, 3, 0, 10, 0, 1])), 0.1)
        self.assertEqual(d.poll(0.1)[3:5], (250).to_bytes(2, "big"))

    def test_exceptions(self):
        d = make("modbus", reply_ms=0)
        d.receive(frame(bytes([1, 3, 0, 50, 0, 1])), 0.0)  # register outside the map
        self.assertEqual(d.poll(0.0), frame(bytes([1, 0x83, 2])))
        d.receive(frame(bytes([1, 6, 0, 0, 0, 1])), 0.0)  # temperature is read-only
        self.assertEqual(d.poll(0.0), frame(bytes([1, 0x86, 2])))
        d.receive(frame(bytes([1, 4, 0, 0, 0, 1])), 0.0)  # function 04 not served
        self.assertEqual(d.poll(0.0), frame(bytes([1, 0x84, 1])))

    def test_silent_on_bad_crc_or_other_slave_then_resyncs(self):
        d = make("modbus", reply_ms=0)
        bad = bytearray(frame(bytes([1, 3, 0, 0, 0, 1])))
        bad[7] ^= 0xFF
        d.receive(bytes(bad) + frame(bytes([2, 3, 0, 0, 0, 1])), 0.0)
        self.assertEqual(d.poll(0.0), b"")
        self.assertGreater(d.bad_crc, 0)
        d.receive(frame(bytes([1, 3, 0, 2, 0, 1])), 0.1)
        self.assertEqual(d.poll(0.1), frame(bytes([1, 3, 2, 0, 0])))

    def test_reply_delay(self):
        d = make("modbus", reply_ms=50)
        d.receive(frame(bytes([1, 3, 0, 2, 0, 1])), 1.0)
        self.assertEqual(d.poll(1.04), b"")
        self.assertNotEqual(d.poll(1.05), b"")


class Gps(unittest.TestCase):
    def test_checksum_known(self):
        self.assertEqual(checksum("PMTK220,200"), "2C")
        self.assertEqual(sentence("PMTK001,220,3"), b"$PMTK001,220,3*30\r\n")

    def test_sentences_valid_and_rate_command(self):
        d = make("gps", rate_hz=1)
        out = drain(d, 0.0, 2.95)
        lines = out.decode().split("\r\n")[:-1]
        self.assertEqual(len(lines), 6)  # RMC + GGA at 0, 1 and 2 s
        for l in lines:
            body, cs = l[1:].split("*")
            self.assertEqual(cs, checksum(body))
        d.receive(b"$PMTK220,200*2C\r\n", 3.0)
        out = drain(d, 3.0, 3.99)
        self.assertTrue(out.startswith(b"$PMTK001,220,3*30\r\n"))
        self.assertEqual(out.count(b"$GPRMC"), 5)

    def test_bad_command_ignored_and_fix_lost(self):
        d = make("gps", fix_lost=[[1, 2]])
        d.receive(b"$PMTK220,200*00\r\n", 0.0)
        self.assertNotIn(b"PMTK001", drain(d, 0.0, 0.5))
        self.assertIn(b",V,", drain(d, 1.0, 1.5))
        self.assertIn(b",A,", drain(d, 2.0, 2.5))

    def test_moves_west(self):
        d = make("gps", course=270.0, speed_ms=100.0)
        a = drain(d, 0.0, 0.0).decode()
        b = drain(d, 10.0, 10.0).decode()
        lon = lambda s: float(s.split(",")[5][:3]) + float(s.split(",")[5][3:]) / 60
        import math
        self.assertAlmostEqual(lon(b) - lon(a), 1000 / (111_320 * math.cos(math.radians(43.4643))), places=3)


class FaultTimeline(unittest.TestCase):
    def test_silence_window(self):
        f = Faults([{"at": 1, "kind": "silence", "for": 2}])
        self.assertEqual(f.outgoing(b"x", 0.5), b"x")
        self.assertEqual(f.outgoing(b"x", 1.5), b"")
        self.assertEqual(f.outgoing(b"x", 3.0), b"x")

    def test_corrupt_flips_exactly_one_bit_per_chunk(self):
        f = Faults([{"at": 0, "kind": "corrupt", "count": 2}], seed=1)
        data = bytes(range(20))
        for _ in range(2):
            out = f.outgoing(data, 0.1)
            diff = sum(bin(a ^ b).count("1") for a, b in zip(out, data))
            self.assertEqual(diff, 1)
        self.assertEqual(f.outgoing(data, 0.2), data)

    def test_noise_once_and_repeatable(self):
        a = Faults([{"at": 0, "kind": "noise", "bytes": 5}], seed=9).outgoing(b"ok", 0.0)
        b = Faults([{"at": 0, "kind": "noise", "bytes": 5}], seed=9).outgoing(b"ok", 0.0)
        self.assertEqual(a, b)
        self.assertEqual(len(a), 7)

    def test_delay_and_deaf(self):
        f = Faults([{"at": 0, "kind": "delay", "for": 1, "ms": 200}, {"at": 5, "kind": "deaf", "for": 1}])
        self.assertEqual(f.outgoing(b"a", 0.1), b"")
        self.assertEqual(f.outgoing(b"", 0.25), b"")
        self.assertEqual(f.outgoing(b"", 0.31), b"a")
        self.assertTrue(f.deaf(5.5))
        self.assertFalse(f.deaf(6.5))

    def test_unknown_or_incomplete_fault_rejected(self):
        with self.assertRaises(ValueError):
            Faults([{"at": 0, "kind": "explode"}])
        with self.assertRaises(ValueError):
            Faults([{"at": 0, "kind": "silence"}])


class ReplayAndLab(unittest.TestCase):
    def test_replay_keeps_timing(self):
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as t:
            for r in [{"t": 0.5, "port": "ser2", "dir": "dev>qnx", "hex": "6869"},
                      {"t": 0.7, "port": "ser2", "dir": "qnx>dev", "hex": "ff"},
                      {"t": 1.5, "port": "ser2", "dir": "dev>qnx", "hex": "21"}]:
                t.write(json.dumps(r) + "\n")
        d = make("replay", trace=t.name)
        self.assertEqual(d.poll(0.4), b"")
        self.assertEqual(d.poll(1.0), b"hi")
        self.assertEqual(d.poll(1.6), b"!")
        self.assertTrue(d.done(2.0))
        os.unlink(t.name)

    def test_replay_synced_to_the_programs_first_write(self):
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as t:
            for r in [{"t": 0.2, "port": "ser2", "dir": "qnx>dev", "hex": "24"},
                      {"t": 0.3, "port": "ser2", "dir": "dev>qnx", "hex": "6f6b"}]:
                t.write(json.dumps(r) + "\n")
        d = make("replay", trace=t.name, sync="qnx")
        self.assertEqual(d.poll(5.0), b"")          # nothing until the program writes
        d.receive(b"$", 7.0)
        self.assertEqual(d.poll(7.05), b"")
        self.assertEqual(d.poll(7.1), b"ok")       # 0.1 s after the write, as recorded
        os.unlink(t.name)

    def test_lab_errors_are_reported_before_the_vm(self):
        def lab(text):
            with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as f:
                f.write(text)
            try:
                return Lab(f.name)
            finally:
                os.unlink(f.name)
        with self.assertRaisesRegex(ValueError, "port 'ser9'"):
            lab('[ports.ser9]\ndevice = "echo"\n')
        with self.assertRaisesRegex(ValueError, "device 'fax'"):
            lab('[ports.ser2]\ndevice = "fax"\n')
        with self.assertRaisesRegex(ValueError, "unknown option"):
            lab('[ports.ser2]\ndevice = "echo"\nspeed = 3\n')
        self.assertEqual(lab('[ports.ser4]\ndevice = "echo"\n').tcp_port("ser4"), 4557)

    def test_shipped_labs_parse(self):
        here = os.path.join(os.path.dirname(__file__), "..", "labs")
        for name in sorted(os.listdir(here)):
            if name.endswith(".toml"):
                Lab(os.path.join(here, name))


if __name__ == "__main__":
    unittest.main()


class DecodeAndPacing(unittest.TestCase):
    def test_modbus_frames_reassembled_across_chunks_and_resync(self):
        from qsl.decode import decode
        req = frame(bytes([1, 3, 0, 0, 0, 2]))
        rep = frame(bytes([1, 3, 4, 0, 215, 3, 245]))
        bad = bytearray(rep)
        bad[4] ^= 1
        recs = [{"t": 0.0, "port": "ser3", "dir": "qnx>dev", "hex": req.hex()},
                {"t": 0.01, "port": "ser3", "dir": "dev>qnx", "hex": rep[:3].hex()},
                {"t": 0.02, "port": "ser3", "dir": "dev>qnx", "hex": rep[3:].hex()},
                {"t": 0.03, "port": "ser3", "dir": "dev>qnx", "hex": (b"\x55\x66" + bytes(bad) + rep).hex()}]
        texts = [x[3] for x in decode(recs)]
        self.assertEqual(texts[0], "Modbus → slave 1: read 2 register(s) from 0")
        self.assertEqual(texts[1], "Modbus ← slave 1: registers [215, 1013]")
        self.assertIn("BAD CRC", texts[2])
        self.assertEqual(texts[-1], "Modbus ← slave 1: registers [215, 1013]")

    def test_nmea_checksum_checked_on_bytes(self):
        from qsl.decode import decode
        good = sentence("GPGGA,1,2")
        bad = bytearray(good)
        bad[3] ^= 0x80  # a flipped high bit: not ASCII any more
        recs = [{"t": 0.0, "port": "ser2", "dir": "dev>qnx", "hex": (good + bytes(bad)).hex()}]
        texts = [x[3] for x in decode(recs)]
        self.assertNotIn("BAD", texts[0])
        self.assertIn("BAD CHECKSUM", texts[1])
        self.assertRegex(texts[1], r"computed [0-9A-F]{2}\)")

    def test_baud_pacing(self):
        from qsl.link import Port
        p = Port("ser2", 0, {"kind": "echo", "options": {}, "faults": [], "seed": 0, "baud": 9600})
        p.txq = b"x" * 960  # one second of a 9600-baud 8N1 line
        sent, t = 0, 0.0
        while t < 0.5:
            t += 0.005
            sent += len(p.ready(t))
        self.assertTrue(470 <= sent <= 490, sent)

    def test_injected_fault_starts_now(self):
        f = Faults([])
        f.add({"kind": "silence", "for": 1}, 10.0)
        self.assertEqual(f.outgoing(b"x", 9.0), b"x")
        self.assertEqual(f.outgoing(b"x", 10.5), b"")
        with self.assertRaises(ValueError):
            f.add({"kind": "silence"}, 0.0)


class Modem(unittest.TestCase):
    def talk(self, d, text, now):
        d.receive(text, now)
        return d.poll(now + 1)

    def test_basic_commands_echo_and_errors(self):
        d = make("modem", reply_ms=0)
        self.assertEqual(self.talk(d, b"AT\r", 0.0), b"AT\r\r\nOK\r\n")  # echo on at power-up
        self.assertEqual(self.talk(d, b"ATE0\r", 0.1), b"ATE0\r\r\nOK\r\n")  # its own echo, then off
        self.assertEqual(self.talk(d, b"ATI\r", 0.2), b"\r\nQSL-M1\r\n\r\nOK\r\n")
        self.assertEqual(self.talk(d, b"AT+FOO\r", 0.3), b"\r\nERROR\r\n")
        self.assertEqual(self.talk(d, b"hello\r", 0.4), b"\r\nERROR\r\n")

    def test_registration_signal_and_lost_network(self):
        d = make("modem", reply_ms=0, register_after=3.0, lose_network=[[10, 12]])
        self.talk(d, b"ATE0\r", 0.0)
        self.assertIn(b"+CREG: 0,2", self.talk(d, b"AT+CREG?\r", 1.0))
        self.assertIn(b"+CSQ: 99,99", self.talk(d, b"AT+CSQ\r", 1.0))
        self.assertIn(b"+CREG: 0,1", self.talk(d, b"AT+CREG?\r", 3.5))
        self.assertIn(b"+CSQ: 18,99", self.talk(d, b"AT+CSQ\r", 3.5))
        self.assertIn(b"+CREG: 0,2", self.talk(d, b"AT+CREG?\r", 11.0))
        self.assertIn(b"NO CARRIER", self.talk(d, b"ATD123;\r", 11.0))

    def test_sms_text_mode(self):
        d = make("modem", reply_ms=0, register_after=0)
        self.talk(d, b"ATE0\r", 0.0)
        self.assertIn(b"+CMS ERROR: 302", self.talk(d, b'AT+CMGS="+15195550100"\r', 0.1))  # PDU mode
        self.talk(d, b"AT+CMGF=1\r", 0.2)
        self.assertEqual(self.talk(d, b'AT+CMGS="+15195550100"\r', 0.3), b"\r\n> ")
        self.assertEqual(self.talk(d, b"unit 7 ok\x1a", 0.4), b"\r\n+CMGS: 1\r\n\r\nOK\r\n")
        self.assertEqual(d.events[-1][1], "SMS to +15195550100: 'unit 7 ok'")

    def test_commands_split_across_chunks(self):
        d = make("modem", reply_ms=0)
        d.receive(b"ATE", 0.0)
        d.receive(b"0\r\nAT", 0.01)
        d.receive(b"\r", 0.02)
        self.assertEqual(d.poll(1.0), b"ATE0\r\n\r\nOK\r\n\r\nOK\r\n")
