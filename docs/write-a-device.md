# Write your own device in 10 minutes

The built-in devices cover a GPS, a Modbus sensor, a modem, a loopback and replays. Your
hardware is probably something else. This guide writes a **weighing scale** as a qsl device,
tests it on the host, then reads it from QNX 8.0 with a fault in the middle. Every output below
is from a real run; the files are in [`labs/guide/`](../labs/guide/).

You need qnx-serial-lab working (`qsl demo` passes) and 10 minutes.

## 1. The protocol

Many industrial scales stream their reading several times a second, one line each:

```
ST,GS,+0012.500kg      stable, gross weight
US,GS,+0012.512kg      unstable: the load is still moving
```

and take one-letter commands: `Z` zeroes the scale (tare), `P` prints one reading now. Ours
sends 5 readings a second, and a new load reads unstable for its first second.

## 2. The device: one class, two methods

A device is a subclass of `qsl.devices.base.Device`. qsl calls **`receive(data, now)`** with
what the QNX program wrote, and **`poll(now)`** every few milliseconds for what to send back.
`now` is the lab's time in seconds, so the device never reads a clock and is easy to test.
`options()` lists what a lab file may set; `note()` adds a line to the run's summary.

[`labs/guide/scale.py`](../labs/guide/scale.py), the essential part (slightly shortened):

```python
from qsl.devices.base import Device


class Scale(Device):
    kind = "scale"

    @classmethod
    def options(cls):
        # load = [[time, kg], …]: what is put on the scale, and when.
        return {"load": [[3, 12.5]], "settle_s": 1.0, "rate_hz": 5}

    def load_at(self, now):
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

    def receive(self, data, now):          # commands from QNX, one per line
        self.rx += data
        while b"\n" in self.rx:
            line, self.rx = self.rx.split(b"\n", 1)
            if line.strip() == b"Z":
                self.zero = self.load_at(now)[0]
                self.note(now, f"zeroed at {self.zero:g} kg")
            elif line.strip() == b"P":
                self.reply += self.reading(now)

    def poll(self, now):                   # a reading every 1/rate_hz s, and replies
        out, self.reply = self.reply, b""
        if now >= self.next:
            self.next = max(self.next + 1 / self.opts["rate_hz"], now)
            out += self.reading(now)
        return out
```

(`__init__` sets `zero`, `rx`, `reply` and `next`; see the file.)

## 3. Test it on the host, without QNX

Because time is a parameter, a few lines of Python check the behaviour at any moment:

```python
from scale import Scale            # PYTHONPATH=.:labs/guide
s = Scale()
print(s.poll(0.0))                 # empty scale
print(s.poll(3.1))                 # 12.5 kg just put on
print(s.poll(4.5))                 # settled
s.receive(b"Z\n", 5.0)
print(s.poll(5.0))                 # zeroed
```

```
b'ST,GS,+0000.000kg\r\n'
b'US,GS,+0012.512kg\r\n'
b'ST,GS,+0012.500kg\r\n'
b'ST,GS,+0000.000kg\r\n'
```

The first version of this guide's scale read *unstable* when empty at power-up; this check is
where it showed.

## 4. A lab: the scale on /dev/ser4, a fault at 8 s

[`labs/guide/scale.toml`](../labs/guide/scale.toml) names the class by file and name, sets
its options, a line speed and a fault, and runs a check on QNX with nothing but the shell:

```toml
[ports.ser4]
device = "scale.py:Scale"        # relative to the lab file
baud = 9600
load = [[3, 12.5]]               # 12.5 kg put on at 3 s
faults = [ { at = 8, kind = "corrupt", count = 1 } ]

[run]
duration = 20
qnx = """
stty raw -echo < /dev/ser4
cat /dev/ser4 > /tmp/scale.txt &
sleep 6
echo Z > /dev/ser4
sleep 4
kill $!
echo "readings: $(grep -c kg /tmp/scale.txt)"
echo "unstable: $(grep -c '^US' /tmp/scale.txt)"
echo "12.5 kg stable: $(grep -c 'ST,GS,+0012.500kg' /tmp/scale.txt)"
echo "reads 0.000 kg: $(grep -c 'ST,GS,+0000.000kg' /tmp/scale.txt)"
"""
expect = ["^unstable: 5$", "^12.5 kg stable: 1[0-2]$", "^reads 0.000 kg: 3[0-9]$"]
```

Work the expectations out before running, from the protocol: 5 readings a second, so 1 s of
settling gives 5 unstable readings; stable at 12.5 kg from 4 s to the zero at about 6.2 s, about
11; 0.000 kg before the load (0–3 s, about 15) and after the zero (about 4 s, about 20).

## 5. Run it on QNX

```
$ qsl run labs/guide/scale.toml
…
summary
  /dev/ser4 (scale): QNX wrote 2 bytes, device sent 969 bytes, 1 fault(s) applied
    [  6.16 s] zeroed at 12.5 kg

QNX program output:
  readings: 51
  unstable: 5
  12.5 kg stable: 11
  reads 0.000 kg: 34
  expect '^unstable: 5$': ok
  expect '^12.5 kg stable: 1[0-2]$': ok
  expect '^reads 0.000 kg: 3[0-9]$': ok

PASS (QNX exit status 0)
```

51 = 5 + 11 + 34 + the one reading with a flipped bit. (Writing this guide, the first run
failed: I had forgotten the 5 Hz and expected 5 to 9 stable readings. QNX was right.)

## 6. Look at the traffic

```
$ qsl show labs/guide/traces/scale-….jsonl
   2.802  ser4  dev → QNX  text   'ST,GS,+0000.000kg'
   3.000  ser4  dev → QNX  text   'US,GS,+0012.512kg'
   …
   6.003  ser4  dev → QNX  text   'ST,GS,+0012.500kg'
   6.163  ser4  QNX → dev  text   'Z'
   6.204  ser4  dev → QNX  text   'ST,GS,+0000.000kg'
   …
   8.001  ser4    FAULT    corrupt: bit flipped in byte 12 of 19
```

A text protocol has no checksum, so the damaged line is not flagged by itself; the FAULT line
says where it is. (For NMEA and Modbus, `qsl show` checks the checksum or CRC of every message.)

## 7. Next

- Add it to a suite: put the lab in a directory and run `qsl test that/dir --junit out.xml`.
- Replay a session from a real scale: record it once, then `device = "replay"` with
  `sync = "qnx"` (see the README).
- Copy [`qsl/devices/modem.py`](../qsl/devices/modem.py) for a command/response protocol, or
  [`qsl/devices/modbus.py`](../qsl/devices/modbus.py) for a binary one with a CRC.
