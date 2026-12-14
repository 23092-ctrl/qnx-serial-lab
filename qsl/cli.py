"""qsl: simulated serial devices for QNX 8.0 programs in QEMU.

    qsl up LAB.toml            boot the QNX VM with the lab's serial ports
    qsl run LAB.toml           run the devices (and the lab's QNX test), record a trace
    qsl down LAB.toml          stop the VM
    qsl check LAB.toml         read the lab file and report errors, without a VM
    qsl devices                the devices and their options
"""
import argparse
import datetime
import os
import subprocess
import sys
import threading

from . import __version__, link, vm
from .devices import DEVICES
from .faults import KINDS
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


def cmd_run(a):
    lab = Lab(a.lab)
    duration = a.duration or lab.duration
    qnx = a.qnx if a.qnx is not None else lab.qnx
    if not vm.running(lab):
        vm.up(lab)
    else:
        vm.start_drivers(lab)
    vm.upload(lab, lab.upload)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir = os.path.join(os.path.dirname(os.path.abspath(lab.path)), "traces")
    os.makedirs(out_dir, exist_ok=True)
    trace = os.path.join(out_dir, f"{os.path.splitext(os.path.basename(lab.path))[0]}-{stamp}.jsonl")

    # The QNX program runs over ssh while the devices run here; its output is the test result.
    result = {}
    if qnx:
        def remote():
            try:
                r = vm.ssh(lab, qnx, timeout=duration + 30)
                result.update(code=r.returncode, out=r.stdout + r.stderr)
            except subprocess.TimeoutExpired:
                result.update(code=None, out="(timed out)")
        th = threading.Thread(target=remote, daemon=True)
    print(f"running {duration:g} s, trace {os.path.relpath(trace)}")
    events = lambda port, t, what: print(f"  [{t:6.2f} s] {port}: {what}")
    started = []

    def stop():
        # Stop with the QNX program, once it has finished (plus a short drain).
        if qnx and not started:
            th.start()
            started.append(True)
        return bool(qnx) and started and not th.is_alive()

    ports = link.run(lab, duration, trace, on_event=events, stop=stop)
    if qnx:
        th.join(timeout=30)
    print("\nsummary")
    for p in ports:
        print(f"  /dev/{p.name} ({p.device.kind}): QNX wrote {p.bytes_in} bytes, device sent {p.bytes_out} bytes, "
              f"{len(p.faults.applied)} fault(s) applied")
        for t, what in p.device.events:
            print(f"    [{t:6.2f} s] {what}")
        if p.device.kind == "modbus":
            print(f"    requests answered: {p.device.served}, frames with a bad CRC dropped: {p.device.bad_crc}")
    if not qnx:
        return 0
    print("\nQNX program output:")
    print("  " + result.get("out", "").rstrip().replace("\n", "\n  "))
    ok = result.get("code") == 0
    for rx in lab.expect:
        hit = bool(rx.search(result.get("out", "")))
        print(f"  expect {rx.pattern!r}: {'ok' if hit else 'MISSING'}")
        ok &= hit
    for rx in lab.reject:
        hit = bool(rx.search(result.get("out", "")))
        print(f"  reject {rx.pattern!r}: {'FOUND' if hit else 'ok'}")
        ok &= not hit
    print(f"\n{'PASS' if ok else 'FAIL'} (QNX exit status {result.get('code')})")
    return 0 if ok else 1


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
