# qnx-serial-lab

**Serial devices for QNX 8.0 programs, without the hardware.** One command boots a QNX 8.0 VM
in QEMU with three serial ports, `/dev/ser2`, `/dev/ser3` and `/dev/ser4`, and puts a simulated
device at the other end of each one: a GPS receiver, a Modbus RTU sensor, a loopback wire, a
recorded session played back, or a device you write in about 50 lines of Python. Faults happen on
a timeline you choose (a cable unplugged, a flipped bit, noise on the line, a slow device), every
byte is recorded, and a lab file can run your QNX program against it all and say PASS or FAIL.

```
 host (Linux)                                         QNX 8.0 in QEMU
 ┌───────────────────────────────┐                    ┌──────────────────────────────┐
 │ qsl run labs/gps.toml         │                    │                              │
 │                               │  TCP 4555 ⇄ UART   │ /dev/ser2  devc-ser8250      │
 │  gps ──▶ faults ──▶ trace ────┼────────────────────┼──▶ your program: read(),     │
 │  modbus ─▶ faults ─▶ trace ───┼── TCP 4556 ⇄ UART ─┼──▶ /dev/ser3   write(),     │
 │  echo / replay / yours ───────┼── TCP 4557 ⇄ UART ─┼──▶ /dev/ser4   termios       │
 │                               │                    │                              │
 │  checks the program's output  │◀──── ssh ──────────┤ nmea_watch, modbus_poll, …   │
 └───────────────────────────────┘                    └──────────────────────────────┘
```

Why: code that talks to GPS receivers, motor controllers, sensors and PLCs is hard to test.
The device is on a bench (or a boat), faults are hard to reproduce, and CI has no serial port.
With qnx-serial-lab the device is a file, the fault happens at second 8 every time, and the
QNX program sees a real 16550 UART through the real QNX driver: nothing in the program changes.

## Build and run: what was tested

| | |
|---|---|
| QNX version | QNX SDP 8.0 (QNX Everywhere license), target OS QNX 8.0.0 |
| Target | x86_64 in QEMU with KVM, image made by `mkqnximage --type=qemu` (the lab's VM); the QNX test programs also cross-build for aarch64le |
| Toolchain | `qcc` from QNX SDP 8.0 (GCC 12.2, `-Vgcc_ntox86_64`, `-Vgcc_ntoaarch64le`) for `qnx/*.c` via [`qnx/build.sh`](qnx/build.sh); the host tool is Python 3.11+ |
| QNX pieces used | `devc-ser8250` (the QNX 16550 serial driver: the image's instance for ser2, a second one started by qsl for ser3/ser4), POSIX termios on `/dev/serN`, `mkqnximage`, ssh to the target |
| Host | Arch Linux, QEMU with KVM |

## Quick start

Needs: a Linux host with `qemu-system-x86_64`, Python 3.11+ (standard library only), and
**QNX SDP 8.0** ([QNX Everywhere](https://www.qnx.com/products/everywhere/) license, free for
non-commercial use) with its `mkqnximage`.

```bash
# Once: a QNX 8.0 image for QEMU, and the QNX test programs
mkdir -p ~/qnx-vm && (cd ~/qnx-vm && mkqnximage --type=qemu --arch=x86_64 --ip=dhcp \
    --ssh-ident=$HOME/.ssh/id_ed25519.pub)
source ~/qnx800/qnxsdp-env.sh && qnx/build.sh          # in bash

pip install .                    # gives the qsl command (or run ./qsl.sh from the checkout)
qsl demo                         # one command: a GPS with faults, read on QNX, the trace decoded
qsl up labs/gps.toml             # boot QNX with /dev/ser2, ser3, ser4 wired to the host
qsl run labs/gps.toml            # devices + faults + the QNX test, PASS or FAIL
qsl test labs/ --junit out.xml   # every lab as a test suite
qsl down labs/gps.toml
```

## Commands

| Command | What it does |
|---|---|
| `qsl up LAB` / `qsl down LAB` | boot or stop the QNX VM with its three serial ports (one VM per image, shared by every lab) |
| `qsl run LAB` | run the lab's devices and its QNX program, record a trace, check the output: PASS or FAIL |
| `qsl test DIR…` | run every lab that has a QNX check, as a test suite: a PASS/FAIL table, `--junit FILE` for CI |
| `qsl show TRACE` | decode a trace: NMEA sentences with their checksum checked, Modbus frames field by field, the faults where they happened (`--faults-only`, `--port`) |
| `qsl watch LAB` | follow a running lab's traffic, decoded, live |
| `qsl inject LAB PORT KIND k=v` | inject a fault by hand while a lab runs: `qsl inject labs/live.toml ser3 silence for=2` |
| `qsl demo` | one command to see it work: a GPS with faults read on QNX with `cat` and `grep` (nothing to build), the trace decoded |
| `qsl check LAB` | read a lab file and report mistakes, without a VM |
| `qsl devices` | the devices, their options, the faults |

## A lab file

```toml
[vm]
image = "~/qnx-vm"            # made by mkqnximage --type=qemu
ssh_port = 2222

[ports.ser2]
device = "gps"
rate_hz = 1
fix_lost = [[9, 12]]          # fix lost from 9 to 12 s; sentences keep coming
faults = [
  { at = 6,  kind = "corrupt", count = 2 },   # two sentences with a flipped bit
  { at = 14, kind = "silence", for = 2.5 },   # cable unplugged
]

[run]
duration = 25
upload = ["../build/x86_64/nmea_watch"]       # copied to /tmp on QNX
qnx = "/tmp/nmea_watch /dev/ser2 20"           # run on QNX while the devices run
expect = ["rate ack: yes", "bad checksum: 2,", "silences: 1,", "fix lost: 1,"]
```

`qsl run` boots the VM if needed, copies the files, connects each device to its port, runs the
QNX command over ssh, records every byte to `labs/traces/<lab>-<time>.jsonl`, and checks the
command's output against `expect` (and `reject`) regular expressions. Exit status 0 is PASS.

## Devices

| Device | What it does |
|---|---|
| `gps` | NMEA 0183 receiver: `$GPRMC` and `$GPGGA` for a vessel on a course, valid checksums. Answers the MediaTek rate command `$PMTK220,<ms>` with `$PMTK001,220,3` and switches rate; ignores commands with a bad checksum. A fix can be lost on a schedule (status V, quality 0, as real receivers report it) |
| `modbus` | Modbus RTU slave: temperature, pressure and status in holding registers 0–2, a writable setpoint at 10. Functions 03 and 06; exception 01 for another function, 02 for a register outside the map; no answer to a bad CRC or another slave address, then it resynchronises, as on a real bus |
| `modem` | Cellular modem, AT commands: `AT`, `ATE0/1`, `ATI`, `AT+CGMI`, `AT+CSQ`, `AT+CREG?`, SMS in text mode (`AT+CMGF=1`, `AT+CMGS`, the `> ` prompt, Ctrl-Z), `ATD…;`, `ERROR` for the rest. Registers `register_after` seconds after power-up; `lose_network` drops the registration on a schedule; echo per command as on real modems |
| `echo` | A loopback wire, with an optional delay |
| `replay` | Plays back what a device sent in a recorded trace, with its timing: the same bytes every run, for regression tests. `sync = "qnx"` starts the playback when the QNX program first writes, so it is aligned with the program and not with the lab's start (without it, a reply recorded at 0.16 s can arrive before the program has opened the port) |
| yours | `device = "devices/thermostat.py:Thermostat"`: a class with `receive(data, now)` and `poll(now)`. **[Write your own device in 10 minutes](docs/write-a-device.md)** walks through a weighing scale, from the class to a PASS on QNX; [`labs/devices/thermostat.py`](labs/devices/thermostat.py) is another example |

## Faults

The same faults work on any device, on a timeline in seconds, repeatable with a `seed`:

| Fault | Effect |
|---|---|
| `silence` (`for`) | nothing reaches QNX: cable unplugged, device dead |
| `corrupt` (`count`) | one bit flipped in each of the next `count` chunks |
| `noise` (`bytes`) | random bytes on the line, once |
| `delay` (`for`, `ms`) | everything arrives `ms` late |
| `deaf` (`for`) | the device does not hear the QNX program |

## Results on QNX 8.0

QNX 8.0.0 x86_64 in QEMU with KVM. Each lab in `labs/` was run with `qsl run`; output trimmed.

**GPS** ([`labs/gps.toml`](labs/gps.toml)), read on QNX by [`qnx/nmea_watch.c`](qnx/nmea_watch.c):

```
  [  6.00 s] ser2: fault corrupt: bit flipped in byte 60 of 139
  [  6.20 s] ser2: fault corrupt: bit flipped in byte 94 of 139
  [ 14.00 s] ser2: fault silence for 2.5 s
QNX program output:
  [ 0.00 s] receiver acknowledged 5 Hz
  [ 5.85 s] bad checksum, sentence dropped
  [ 6.05 s] bad checksum, sentence dropped
  [ 8.85 s] FIX LOST
  [11.85 s] FIX acquired
  [14.66 s] GPS SILENT for 1 s
  [16.46 s] GPS back
  sentences: 167 (rmc 83), bad checksum: 2, silences: 1, fix lost: 1, rate ack: yes
PASS
```

**Modbus** ([`labs/modbus.toml`](labs/modbus.toml)), polled every 200 ms by
[`qnx/modbus_poll.c`](qnx/modbus_poll.c): the sensor unplugged for 1.5 s, 3 replies with a
flipped bit, then a burst of noise.

```
  setpoint 25.0 °C: acknowledged
  [ 4.10 s] no answer (timeout)            … 4 in all
  [ 7.85 s] bad or short reply (11 bytes), dropped   … 3, then 1 more after the noise
  requests: 76, ok: 68, timeouts: 4, bad crc: 4, exceptions: 0
PASS
```

**Three devices at once** ([`labs/three-devices.toml`](labs/three-devices.toml)): the GPS on
ser2 and the sensor on ser3 read by two QNX programs at the same time, and the loopback on ser4
checked with `stty` and `head`; each device with its own faults. PASS.

**Replay** ([`labs/gps-replay.toml`](labs/gps-replay.toml)): the GPS session recorded above,
played back to `nmea_watch`: the same lines and counts. PASS.

**Your own device** ([`labs/thermostat.toml`](labs/thermostat.toml)): a thermostat with an
ASCII protocol, driven from the QNX shell (`TEMP?`, `SET 24.0`, six seconds later `TEMP 24.0`). PASS.

**A cellular modem** ([`labs/modem.toml`](labs/modem.toml)), driven on QNX by
[`qnx/at_probe.c`](qnx/at_probe.c) like a telemetry unit at boot: registration after 3 s, an
SMS, then the network lost for 2 s and the modem silent for 2 s.

```
  ATE0: OK
  modem: QSL-M1
  [ 2.98 s] registered on the network
  signal: rssi 18 (-77 dBm)
  SMS: +CMGS: 1
  [10.08 s] NETWORK LOST (+CREG: 0,2)
  [12.34 s] network back
  [16.16 s] MODEM NOT ANSWERING
  [17.23 s] modem back
  registered: yes, rssi: 18, sms: sent, network lost: 1, not answering: 1
PASS
```

**An existing program, unchanged** ([`labs/extra/libserialport-gps.toml`](labs/extra/libserialport-gps.toml)):
`gps_monitor` from [libserialport-qnx](https://github.com/23092-ctrl/libserialport-qnx), which
reads a GPS through libserialport, run against the simulated GPS at 9600 baud with faults:

```
  [  0.0 s] receiver acknowledged command 220 (status 3)
  [  4.9 s] bad checksum, sentence dropped (1 so far)
  [  5.2 s] bad checksum, sentence dropped (2 so far)
  [  7.9 s] FIX LOST: position not valid
  [ 14.8 s] GPS SILENT: no valid sentence for 1000 ms
  20 s: 171 valid sentences (85 RMC, 4.2/s), 2 with a bad checksum
PASS
```

**The whole suite:**

```
$ qsl test labs/ labs/guide labs/extra --junit results.xml
gps-replay           PASS   20.9 s
gps                  PASS   20.9 s
live                 PASS   20.9 s
modbus               PASS   15.9 s
modem                PASS   21.4 s
thermostat           PASS    6.4 s
three-devices        PASS   16.0 s
scale                PASS   10.4 s
libserialport-gps    PASS   20.9 s

9/9 passed
```

**Faults by hand, watched live** ([`labs/live.toml`](labs/live.toml)): a Modbus sensor at
9600 baud with no scripted faults; `qsl inject` from another terminal, `qsl watch` in a third:

```
$ qsl inject labs/live.toml ser3 corrupt count=2
ser3: corrupt count=2 injected

$ qsl watch labs/live.toml
  13.501  ser3    FAULT    injected by hand: {'kind': 'corrupt', 'count': 2}
  13.465  ser3  QNX → dev  Modbus → slave 1: read 3 register(s) from 0
  13.511  ser3    FAULT    corrupt: bit flipped in byte 6 of 11
  13.511  ser3  dev → QNX  Modbus 01 03 06 00 e6 03 b6 00 00 c8 d5   ✗ BAD CRC / garbled (11 bytes)
  13.666  ser3  QNX → dev  Modbus → slave 1: read 3 register(s) from 0
  13.713  ser3    FAULT    corrupt: bit flipped in byte 0 of 11
  13.713  ser3  dev → QNX  Modbus 11 03 06 00 e6 03 f6 00 00 c8 d5   ✗ BAD CRC / garbled (11 bytes)
  13.867  ser3  QNX → dev  Modbus → slave 1: read 3 register(s) from 0
  13.913  ser3  dev → QNX  Modbus ← slave 1: registers [230, 1014, 0]
```

and modbus_poll on QNX counted the same: `timeouts: 5, bad crc: 3` (a 2 s silence, the two
flipped bits, then 8 bytes of noise).

27 host tests (`python3 -m unittest discover -s tests -t .`) check the devices against known
values (CRC-16/MODBUS of "123456789" is 0x4B37, the NMEA checksum of `PMTK220,200` is 2C), the
Modbus exceptions and resynchronisation, the modem's AT commands, echo and SMS, the fault timeline, the trace decoder, line-speed
pacing, injected faults, replay timing and the lab file errors. They run
on every push in GitHub Actions; the QNX labs need the SDP and run locally.

## The QNX connection, file by file

- [`qsl/vm.py`](qsl/vm.py), `qemu_command()` and `start_drivers()`: boots the QNX 8.0 image with
  three 16550 UARTs and starts `devc-ser8250 -u3 3e8,5 -u4 2e8,7` on QNX for the two that the
  image's driver does not probe; `upload()` copies QNX binaries to the target.
- [`qnx/`](qnx/): the QNX programs under test (`nmea_watch.c`, `modbus_poll.c`, `at_probe.c`),
  built with `qcc` by [`qnx/build.sh`](qnx/build.sh) for x86_64 and aarch64le.
- [`labs/`](labs/): each lab runs a program on QNX 8.0 and checks what it reports; the outputs
  below are from QNX. `labs/extra/libserialport-gps.toml` runs a QNX binary from another
  project (libserialport-qnx) unchanged.

## Why it matters for QNX

QNX runs the machines that talk serial: marine navigation, industrial controllers, medical
devices, vehicle telematics. In those systems a GPS that goes silent or a Modbus reply with a
flipped bit is not an edge case; it is the fault the safety analysis is written for, and the
code that handles it has to be tested as carefully as the rest. qnx-serial-lab lets that code
be tested on a laptop and in CI, with the real QNX driver and the faults on cue, long before
the hardware is on the bench.

## How it works

- **Three UARTs in QEMU.** `/dev/ser1` stays the console. `/dev/ser2` is the PC's COM2, which the
  image's own `devc-ser8250` finds. `/dev/ser3` and `/dev/ser4` are extra `isa-serial` 16550s
  at 0x3E8 and 0x2E8 on IRQ 5 and 7 (free on QEMU's `pc` machine, so they share no interrupt
  with COM1 and COM2); the image's driver does not probe them, so `qsl` starts a second
  `devc-ser8250 -u3 3e8,5 -u4 2e8,7` over ssh. Each UART's far end is a TCP socket on the host.
- **One loop on the host.** `select()` on the three sockets every 5 ms: bytes from QNX go to the
  device, the device's output goes through the fault timeline, then to QNX. Every chunk is
  written to the trace as one JSON line (`t`, `port`, `dir`, `hex`, and the faults applied).
- **Your program does not change.** It opens `/dev/serN` and uses termios, `read()` and
  `write()`, as with a physical port. [`qnx/serial.h`](qnx/serial.h) is the 40 lines of setup
  the examples share.

## Limits

- Tested on one host (Arch Linux, QEMU with KVM) with the QNX 8.0 image `mkqnximage` makes.
- QEMU x86_64 only: the QNX test programs also cross-build for aarch64le, but the lab boots the
  x86_64 image. Three device ports (ser2–ser4), at most.
- The emulated UART does not reproduce electrical timing: baud-rate mismatches, framing errors
  and break conditions are not simulated (a flipped bit is the closest fault).
- QEMU's TCP link and the VM add their own latency; timings are right to tens of milliseconds,
  not microseconds.
- The GitHub Actions run covers the host side only; the QNX labs need a QNX SDP 8.0 license.

## Layout

| Path | Contents |
|---|---|
| `qsl/` | the tool: `cli.py`, `lab.py` (lab files), `vm.py` (QEMU and ssh), `link.py` (the loop, line speed, traces), `runner.py` (a lab run, JUnit), `decode.py` (NMEA, Modbus), `faults.py`, `devices/` |
| `labs/` | ready-to-run labs, a recorded GPS session, an example device of your own; `labs/extra/` needs libserialport-qnx |
| `qnx/` | QNX test programs in C (POSIX termios): `nmea_watch`, `modbus_poll`, `at_probe`; `build.sh` (x86_64 and aarch64le) |
| `docs/` | [the device-writing guide](docs/write-a-device.md), how the video was made |
| `tests/` | host tests |

## License

MIT. Built for the QNX Global Hackathon 2026 (Developer Tooling & Host Tools), with Claude Code
(Anthropic's Claude), directed, reviewed and tested by the author.
