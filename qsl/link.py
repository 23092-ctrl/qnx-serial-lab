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


def run(lab, duration, trace_path, on_event=None, stop=None):
    """Runs the devices for `duration` seconds (or until stop() is true). Returns the ports."""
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

        seen = {p.name: 0 for p in ports}
        while True:
            now = time.monotonic() - t0
            if now >= duration or (stop and stop()):
                break
            readable, _, _ = select.select(list(by_sock), [], [], 0.005)
            now = time.monotonic() - t0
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
                out = p.faults.outgoing(p.device.poll(now), now)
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
