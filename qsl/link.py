"""Connects each device to its QEMU serial port, injects the faults and records every byte.

QEMU serves each extra UART as a TCP socket on the host. One loop, one thread: select on all
the sockets with a 5 ms timeout, hand what the QNX side wrote to the device, poll the device,
pass its output through the faults, send it. Every chunk goes to a trace (JSON lines), which
`device = "replay"` can play back later.
"""
import json
import select
import socket
import time

from .devices import make
from .faults import Faults


class Port:
    def __init__(self, name, tcp_port, spec):
        self.name = name
        self.tcp_port = tcp_port
        self.device = make(spec["kind"], spec.get("base_dir", "."), **spec["options"])
        self.faults = Faults(spec["faults"], spec["seed"])
        self.sock = None
        self.bytes_in = self.bytes_out = 0
        # Line speed: 10 bits per byte (8N1); credit in bytes, refilled with time.
        self.rate = spec.get("baud", 0) / 10
        self.txq = b""
        self.credit = 0.0
        self.last = 0.0

    def ready(self, now):
        """What may be sent now at the port's line speed."""
        if not self.rate:
            out, self.txq = self.txq, b""
            return out
        self.credit = min(self.credit + (now - self.last) * self.rate, max(self.rate * 0.02, 16))
        self.last = now
        n = int(self.credit)
        out, self.txq = self.txq[:n], self.txq[n:]
        self.credit -= len(out)
        return out

    def connect(self, timeout=10.0):
        end = time.monotonic() + timeout
        while True:
            try:
                self.sock = socket.create_connection(("127.0.0.1", self.tcp_port), timeout=2)
                self.sock.settimeout(None)  # select() decides when to read; sends block
                return
            except OSError:
                if time.monotonic() > end:
                    raise RuntimeError(f"{self.name}: nothing listens on 127.0.0.1:{self.tcp_port} (is the VM up?)")
                time.sleep(0.2)


def run(lab, duration, trace_path, on_event=None, stop=None, control=None):
    """Runs the devices for `duration` seconds (or until stop() is true). Returns the ports.

    `control` is a list that another thread may append commands to while the lab runs:
    ("inject", port, {"kind": "silence", "for": 2}) applies a fault from now on.
    """
    ports = [Port(n, lab.tcp_port(n), spec) for n, spec in lab.ports.items()]
    for p in ports:
        p.connect()
    by_sock = {p.sock: p for p in ports}
    t0 = time.monotonic()
    with open(trace_path, "w", encoding="utf-8") as trace:
        def log(p, now, direction, data, note=None):
            r = {"t": round(now, 4), "port": p.name, "dir": direction, "hex": data.hex()}
            if note:
                r["note"] = note
            trace.write(json.dumps(r) + "\n")
            trace.flush()  # qsl watch follows the trace while the lab runs

        seen = {p.name: 0 for p in ports}
        while True:
            now = time.monotonic() - t0
            if now >= duration or (stop and stop()):
                break
            readable, _, _ = select.select(list(by_sock), [], [], 0.005)
            now = time.monotonic() - t0
            while control:
                cmd, name, fault = control.pop(0)
                port = next((p for p in ports if p.name == name), None)
                if cmd == "inject" and port:
                    try:
                        port.faults.add(fault, now)
                        log(port, now, "fault", b"", f"injected by hand: {fault}")
                        if on_event:
                            on_event(name, now, f"fault injected by hand: {fault}")
                    except ValueError as e:
                        if on_event:
                            on_event(name, now, f"inject refused: {e}")
            for s in readable:
                p = by_sock[s]
                try:
                    data = s.recv(4096)
                except BlockingIOError:
                    continue
                if not data:
                    raise RuntimeError(f"{p.name}: QEMU closed the connection")
                p.bytes_in += len(data)
                deaf = p.faults.deaf(now)
                log(p, now, "qnx>dev", data, "deaf: not delivered" if deaf else None)
                if not deaf:
                    p.device.receive(data, now)
            for p in ports:
                p.txq += p.faults.outgoing(p.device.poll(now), now)
                out = p.ready(now)
                for t, what in p.faults.applied[seen[p.name]:]:
                    log(p, t, "fault", b"", what)
                    if on_event:
                        on_event(p.name, t, "fault " + what)
                seen[p.name] = len(p.faults.applied)
                if out:
                    p.sock.sendall(out)
                    p.bytes_out += len(out)
                    log(p, now, "dev>qnx", out)
    for p in ports:
        p.sock.close()
    return ports
