"""qsl: simulated serial devices for QNX 8.0 programs in QEMU.

    qsl demo                   see it work in one command (needs only the QNX image)
    qsl up LAB.toml            boot the QNX VM with the lab's serial ports
    qsl run LAB.toml           run the devices (and the lab's QNX test), record a trace
    qsl test labs/ [--junit F] run every lab with a QNX test: PASS/FAIL table, JUnit XML
    qsl show TRACE             decode a trace: NMEA, Modbus frames, faults
    qsl watch LAB.toml         follow a running lab's traffic, decoded
    qsl inject LAB PORT KIND   inject a fault into a running lab (silence for=2 …)
    qsl down LAB.toml          stop the VM
    qsl check LAB.toml         read the lab file and report errors, without a VM
    qsl devices                the devices and their options
"""
import argparse
import json
import os
import socket
import sys
import threading
import time

from . import __version__, decode, runner, vm
from .devices import DEVICES
from .faults import KINDS, Faults
from .lab import Lab


def cmd_devices(_):
    for kind, cls in sorted(DEVICES.items()):
        doc = (cls.__doc__ or sys.modules[cls.__module__].__doc__ or "").strip().splitlines()[0]
        print(f"{kind:8} {doc}")
        for k, v in cls.options().items():
            print(f"{'':8}   {k} = {v!r}")
    print("\nfaults (any device):", ", ".join(f"{k} ({', '.join(sorted(v))})" for k, v in KINDS.items()))


def cmd_check(a):
    lab = Lab(a.lab)
    for name, spec in lab.ports.items():
        print(f"/dev/{name}: {spec['kind']} {spec['options'] or ''} faults: {len(spec['faults'])}")
    print(f"run: {lab.duration:g} s" + (f", QNX: {lab.qnx}" if lab.qnx else ""))


def cmd_up(a):
    vm.up(Lab(a.lab))


def cmd_down(a):
    pid = vm.down(Lab(a.lab))
    print(f"VM stopped (pid {pid})" if pid else "VM was not running")


def print_result(lab, res):
    print("\nsummary")
    for p in res.ports:
        print(f"  /dev/{p.name} ({p.device.kind}): QNX wrote {p.bytes_in} bytes, device sent {p.bytes_out} bytes, "
              f"{len(p.faults.applied)} fault(s) applied")
        for t, what in p.device.events:
            print(f"    [{t:6.2f} s] {what}")
        if p.device.kind == "modbus":
            print(f"    requests answered: {p.device.served}, frames with a bad CRC dropped: {p.device.bad_crc}")
    if res.error:
        print(f"\nERROR: {res.error}")
    if lab.qnx or res.output:
        print("\nQNX program output:")
        print("  " + res.output.rstrip().replace("\n", "\n  "))
        for kind, pattern, ok in res.checks:
            print(f"  {kind} {pattern!r}: {'ok' if ok else ('MISSING' if kind == 'expect' else 'FOUND')}")
        print(f"\n{'PASS' if res.ok else 'FAIL'} (QNX exit status {res.code})")


def control_server(lab, control):
    """Accepts `qsl inject` commands on a local socket while the lab runs."""
    path = vm.control_path(lab)
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(path)
    srv.listen(4)

    def serve():
        while True:
            try:
                c, _ = srv.accept()
            except OSError:
                return
            # One bad client must not stop the server: later injections still work.
            try:
                with c:
                    msg = json.loads(c.makefile().readline())
                    control.append(("inject", msg["port"], msg["fault"]))
                    c.sendall(b"ok\n")
            except (OSError, ValueError, KeyError):
                pass
    threading.Thread(target=serve, daemon=True).start()
    return srv, path


def cmd_run(a):
    lab = Lab(a.lab)
    control = []
    srv, sock = control_server(lab, control)
    events = lambda port, t, what: print(f"  [{t:6.2f} s] {port}: {what}", flush=True)
    print(f"running {a.duration or lab.duration:g} s (inject faults by hand: qsl inject {a.lab} PORT KIND …)", flush=True)
    try:
        res = runner.run_lab(lab, a.duration, a.qnx, on_event=events, control=control)
    finally:
        srv.close()
        os.unlink(sock)
    print(f"trace {os.path.relpath(res.trace)}")
    print_result(lab, res)
    return 0 if res.ok else 1


def lab_files(paths):
    out = []
    for p in paths:
        if os.path.isdir(p):
            out += sorted(os.path.join(p, f) for f in os.listdir(p) if f.endswith(".toml"))
        else:
            out.append(p)
    return out


def cmd_test(a):
    labs = [Lab(p) for p in lab_files(a.labs)]
    labs = [l for l in labs if l.qnx]  # a test suite runs the labs that check something
    if not labs:
        raise ValueError("no lab with a [run] qnx command among " + ", ".join(a.labs))
    results = []
    for lab in labs:
        name = os.path.splitext(os.path.basename(lab.path))[0]
        print(f"{name:20} ", end="", flush=True)
        res = runner.run_lab(lab)
        results.append(res)
        why = "" if res.ok else "  " + (res.error or "; ".join(f"{k} {p!r}" for k, p, ok in res.checks if not ok) or f"exit {res.code}")
        print(f"{'PASS' if res.ok else 'FAIL'}  {res.seconds:5.1f} s{why}", flush=True)
    passed = sum(r.ok for r in results)
    print(f"\n{passed}/{len(results)} passed")
    if a.junit:
        runner.junit(results, a.junit)
        print(f"JUnit XML: {a.junit}")
    return 0 if passed == len(results) else 1


def cmd_show(a):
    records = decode.load(a.trace)
    for x in decode.decode(records, set(a.port) if a.port else None):
        if a.faults_only and x[2] != "fault" and "✗" not in x[3]:
            continue
        print(decode.fmt(*x))


def cmd_watch(a):
    """Follows the newest trace of a lab while it runs, decoded."""
    lab = Lab(a.lab)
    d = os.path.join(os.path.dirname(os.path.abspath(lab.path)), "traces")
    stem = os.path.splitext(os.path.basename(lab.path))[0] + "-"
    start = time.time()
    print(f"waiting for a run of {a.lab} (qsl run in another terminal)…", flush=True)
    while True:
        cands = [os.path.join(d, f) for f in os.listdir(d)] if os.path.isdir(d) else []
        cands = [c for c in cands if os.path.basename(c).startswith(stem) and os.path.getmtime(c) >= start - 2]
        if cands:
            break
        time.sleep(0.3)
    path = max(cands, key=os.path.getmtime)
    print(f"following {os.path.relpath(path)}", flush=True)
    kinds = {n: "modbus" if s["kind"] == "modbus" else "lines" for n, s in lab.ports.items()}
    dec = decode.Decoder(kinds)
    idle = 0.0
    with open(path, encoding="utf-8") as f:
        while idle < a.idle:
            line = f.readline()
            if not line.endswith("\n"):
                f.seek(f.tell() - len(line))
                time.sleep(0.1)
                idle += 0.1
                continue
            idle = 0.0
            for x in dec.feed(json.loads(line)):
                print(decode.fmt(*x), flush=True)


DEMO = """# Written by `qsl demo`: a GPS with faults on /dev/ser2, read with QNX's own shell tools.
[vm]
image = "{image}"
ssh_port = {ssh_port}

[ports.ser2]
device = "gps"
baud = 9600
fix_lost = [[6, 8]]
seed = 1
faults = [
  {{ at = 4,  kind = "corrupt", count = 2 }},
  {{ at = 10, kind = "silence", for = 2 }},
]

[run]
duration = 25
qnx = \"\"\"
stty raw -echo < /dev/ser2
cat /dev/ser2 > /tmp/qsl-demo.txt &
sleep 14
kill $!
echo "sentences read on QNX: $(grep -c GPRMC /tmp/qsl-demo.txt)"
echo "fix lost (status V): $(grep -c ',V,' /tmp/qsl-demo.txt)"
\"\"\"
expect = ["sentences read on QNX: 1[0-9]", "fix lost .status V.: [12]"]
"""


def cmd_demo(a):
    """One command to see it work: a GPS with faults, read on QNX, the trace decoded."""
    image = os.path.expanduser(a.image)
    os.makedirs(os.path.join(image, ".qsl"), exist_ok=True)
    path = os.path.join(image, ".qsl", "demo.toml")
    with open(path, "w", encoding="utf-8") as f:
        f.write(DEMO.format(image=image, ssh_port=a.ssh_port))
    lab = Lab(path)
    print("qsl demo: a GPS on /dev/ser2 with 2 corrupted sentences at 4 s, its fix lost at 6 s,\n"
          "and its cable unplugged at 10 s; read on QNX with cat and grep.\n", flush=True)
    events = lambda port, t, what: print(f"  [{t:6.2f} s] {port}: {what}", flush=True)
    res = runner.run_lab(lab, on_event=events)
    print("\nOn QNX:")
    print("  " + res.output.rstrip().replace("\n", "\n  "))
    print(f"\nThe trace, decoded (qsl show {res.trace} --faults-only):")
    for x in decode.decode(decode.load(res.trace)):
        if x[2] == "fault" or "✗" in x[3]:
            print(decode.fmt(*x))
    print(f"\n{'PASS' if res.ok else 'FAIL'}" + (f": {res.error}" if res.error else ""))
    print(f"\nLab file used: {path}\nNext: qsl devices, then write your own lab (see the README).")
    return 0 if res.ok else 1


def cmd_inject(a):
    lab = Lab(a.lab)
    fault = {"kind": a.kind}
    for kv in a.params:
        k, _, v = kv.partition("=")
        fault[k] = float(v) if "." in v else int(v)
    Faults([dict(fault, at=0)])  # validate here, with a clear message
    path = vm.control_path(lab)
    c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        c.connect(path)
    except OSError:
        raise RuntimeError(f"no lab running for {a.lab} (start it with qsl run)")
    with c:
        c.sendall((json.dumps({"port": a.port, "fault": fault}) + "\n").encode())
        c.settimeout(5)
        if c.recv(16).strip() != b"ok":
            raise RuntimeError("the running lab did not acknowledge the fault")
        print(f"{a.port}: {a.kind} {' '.join(a.params)} injected")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="qsl", description="Simulated serial devices for QNX 8.0 programs in QEMU.")
    ap.add_argument("--version", action="version", version=f"qsl {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn, helptext in [("up", cmd_up, "boot the VM with the lab's ports"), ("down", cmd_down, "stop the VM"),
                               ("check", cmd_check, "read a lab file, report errors")]:
        s = sub.add_parser(name, help=helptext)
        s.add_argument("lab")
        s.set_defaults(fn=fn)
    s = sub.add_parser("run", help="run the devices and the lab's QNX test, record a trace")
    s.add_argument("lab")
    s.add_argument("--duration", type=float)
    s.add_argument("--qnx", help="command to run on QNX instead of the lab's")
    s.set_defaults(fn=cmd_run)
    s = sub.add_parser("test", help="run labs as a test suite: PASS/FAIL table, JUnit XML")
    s.add_argument("labs", nargs="+", help="lab files or directories")
    s.add_argument("--junit", help="write JUnit XML here")
    s.set_defaults(fn=cmd_test)
    s = sub.add_parser("show", help="decode a trace: NMEA sentences, Modbus frames, faults")
    s.add_argument("trace")
    s.add_argument("--port", action="append", help="only this port (repeatable)")
    s.add_argument("--faults-only", action="store_true", help="only faults and damaged messages")
    s.set_defaults(fn=cmd_show)
    s = sub.add_parser("watch", help="follow a running lab's traffic, decoded")
    s.add_argument("lab")
    s.add_argument("--idle", type=float, default=5.0, help="stop after this many silent seconds")
    s.set_defaults(fn=cmd_watch)
    s = sub.add_parser("inject", help="inject a fault into a running lab: qsl inject LAB ser3 silence for=2")
    s.add_argument("lab")
    s.add_argument("port")
    s.add_argument("kind", choices=sorted(KINDS))
    s.add_argument("params", nargs="*", help="key=value: for=2, count=3, bytes=16, ms=400")
    s.set_defaults(fn=cmd_inject)
    s = sub.add_parser("demo", help="see it work: a GPS with faults, read on QNX, the trace decoded")
    s.add_argument("--image", default="~/qnx-vm", help="directory made by mkqnximage --type=qemu")
    s.add_argument("--ssh-port", type=int, default=2222)
    s.set_defaults(fn=cmd_demo)
    s = sub.add_parser("devices", help="list the devices and their options")
    s.set_defaults(fn=cmd_devices)
    a = ap.parse_args(argv)
    try:
        return a.fn(a) or 0
    except (ValueError, RuntimeError, FileNotFoundError) as e:
        print(f"qsl: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
